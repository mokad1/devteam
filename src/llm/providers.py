"""
LLM Provider abstraction — normalizes Anthropic and OpenAI-compatible (DeepSeek) APIs
into a single interface for the agent run loop.

Supports:
  - Anthropic (via anthropic SDK)
  - DeepSeek (via openai SDK, OpenAI-compatible endpoint)
  - Any OpenAI-compatible provider (custom base_url)
"""

from __future__ import annotations

import json
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..utils import config, logger


# ── API Retry ───────────────────────────────────────────

def _retry_api_call(fn, max_retries: int = 3):
    """Wrap an API call with exponential backoff for transient errors."""
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as e:
            msg = str(e).lower()
            # Retry on rate limits, server errors, timeouts; NOT on auth/billing errors
            retryable = any(kw in msg for kw in (
                "rate_limit", "server_error", "timeout", "overloaded",
                "internal error", "503", "502", "504", "429", "connection",
            ))
            if not retryable or attempt == max_retries:
                raise
            wait = 2 ** attempt
            logger.get().warning(
                f"API call failed (attempt {attempt}/{max_retries}), "
                f"retrying in {wait}s: {str(e)[:120]}"
            )
            time.sleep(wait)


# ── Normalized types ────────────────────────────────────

@dataclass
class NormalizedToolCall:
    id: str
    name: str
    input: dict


@dataclass
class NormalizedResponse:
    text: str
    tool_calls: list[NormalizedToolCall]


# ── Anthropic-formatted tool definitions ────────────────

SHARED_TOOLS_ANTHROPIC: list[dict] = [
    {
        "name": "read_file",
        "description": "Read the contents of a file in the shared workspace.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path relative to the workspace root, e.g. 'src/app.py'"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "write_file",
        "description": "Write (create or overwrite) a file in the shared workspace.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path relative to workspace root."},
                "content": {"type": "string", "description": "Complete file content."}
            },
            "required": ["path", "content"]
        }
    },
    {
        "name": "list_files",
        "description": "List files and directories in the workspace at a given path.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path relative to workspace root. Use '.' for root."}
            },
            "required": ["path"]
        }
    },
    {
        "name": "search_code",
        "description": "Search for a pattern (regex) across files in the workspace.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regex pattern to search for."},
                "path": {"type": "string", "description": "Subdirectory to search in. Use '.' for entire workspace."}
            },
            "required": ["pattern", "path"]
        }
    },
    {
        "name": "run_command",
        "description": "Run a shell command and return stdout/stderr.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute."}
            },
            "required": ["command"]
        }
    },
    {
        "name": "handoff",
        "description": "Signal completion and hand off to the next agent.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "needs_clarification", "blocked"]},
                "summary": {"type": "string", "description": "Concise summary of what was accomplished."},
                "artifacts": {"type": "array", "items": {"type": "string"}, "description": "List of file paths produced."},
                "notes_for_next": {"type": "string", "description": "Context or instructions for the next agent."}
            },
            "required": ["status", "summary", "artifacts", "notes_for_next"]
        }
    },
]


def anthropic_tools_to_openai(tools: list[dict]) -> list[dict]:
    """Convert Anthropic-format tool definitions to OpenAI format."""
    result = []
    for t in tools:
        result.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("input_schema", {}),
            }
        })
    return result


# ── Abstract Provider ───────────────────────────────────

class LLMProvider(ABC):
    """Abstract interface for LLM backends."""

    @abstractmethod
    def create_message(
        self,
        model: str,
        messages: list[dict],
        tools: list[dict],
        system_prompt: str,
        max_tokens: int,
        temperature: float,
    ) -> NormalizedResponse:
        ...


# ── Anthropic Provider ──────────────────────────────────

class AnthropicProvider(LLMProvider):
    """Provider for the Anthropic API (Claude models)."""

    def __init__(self, api_key: str):
        import anthropic
        self._client = anthropic.Anthropic(api_key=api_key)

    def create_message(self, model, messages, tools, system_prompt, max_tokens, temperature):
        api_messages = self._normalize_messages(messages)

        def _call():
            return self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                system=system_prompt,
                messages=api_messages,
                tools=tools,
            )

        response = _retry_api_call(_call)

        text_parts = []
        tool_calls = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(NormalizedToolCall(
                    id=block.id,
                    name=block.name,
                    input=block.input,
                ))

        return NormalizedResponse(
            text="\n".join(text_parts),
            tool_calls=tool_calls,
        )

    @staticmethod
    def _normalize_messages(messages: list[dict]) -> list[dict]:
        """Merge consecutive same-role messages (Anthropic requirement)."""
        result = []
        for m in messages:
            if not result:
                result.append(m)
                continue
            prev = result[-1]
            if prev["role"] == m["role"]:
                prev_content = prev["content"]
                new_content = m["content"]
                if isinstance(prev_content, str) and isinstance(new_content, str):
                    prev["content"] = prev_content + "\n\n" + new_content
                elif isinstance(prev_content, list) and isinstance(new_content, list):
                    prev["content"] = prev_content + new_content
                else:
                    result.append(m)
            else:
                result.append(m)
        return result


# ── OpenAI-Compatible Provider (DeepSeek, etc.) ─────────

class OpenAICompatibleProvider(LLMProvider):
    """Provider for OpenAI-compatible APIs (DeepSeek, OpenAI, etc.)."""

    def __init__(self, api_key: str, base_url: str):
        from openai import OpenAI
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self._base_url = base_url

    def create_message(self, model, messages, tools, system_prompt, max_tokens, temperature):
        from openai import NOT_GIVEN

        # Convert Anthropic-format tools to OpenAI format
        oai_tools = anthropic_tools_to_openai(tools) if tools else NOT_GIVEN

        # Build messages with system prompt as first message
        api_messages: list[dict] = []
        if system_prompt:
            api_messages.append({"role": "system", "content": system_prompt})
        api_messages.extend(self._convert_messages(messages))

        def _call():
            return self._client.chat.completions.create(
                model=model,
                messages=api_messages,
                tools=oai_tools,
                max_tokens=max_tokens,
                temperature=temperature,
            )

        response = _retry_api_call(_call)

        choice = response.choices[0]
        msg = choice.message

        text = msg.content or ""
        tool_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append(NormalizedToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    input=args,
                ))

        return NormalizedResponse(text=text, tool_calls=tool_calls)

    @staticmethod
    def _convert_messages(messages: list[dict]) -> list[dict]:
        """
        Convert our internal message format to OpenAI format.

        Internal format uses Anthropic-style content blocks:
          {"role": "assistant", "content": [
              {"type": "text", "text": "..."},
              {"type": "tool_use", "id": "...", "name": "...", "input": {...}}
          ]}
          {"role": "user", "content": [
              {"type": "tool_result", "tool_use_id": "...", "content": "..."}
          ]}

        OpenAI format:
          {"role": "assistant", "content": "...", "tool_calls": [...]}
          {"role": "tool", "tool_call_id": "...", "content": "..."}
        """
        result = []
        for m in messages:
            role = m["role"]
            content = m["content"]

            if isinstance(content, str):
                result.append({"role": role, "content": content})
                continue

            if not isinstance(content, list):
                result.append({"role": role, "content": str(content)})
                continue

            # Anthropic-style content blocks → OpenAI format
            text_parts = []
            tool_calls = []
            tool_results = []

            for block in content:
                if isinstance(block, dict):
                    btype = block.get("type", "")
                    if btype == "text":
                        text_parts.append(block.get("text", ""))
                    elif btype == "tool_use":
                        tool_calls.append({
                            "id": block["id"],
                            "type": "function",
                            "function": {
                                "name": block["name"],
                                "arguments": json.dumps(block["input"], ensure_ascii=False),
                            }
                        })
                    elif btype == "tool_result":
                        tool_results.append({
                            "role": "tool",
                            "tool_call_id": block["tool_use_id"],
                            "content": block["content"],
                        })
                elif isinstance(block, dict) and "tool_call_id" in block:
                    tool_results.append(block)

            if tool_results:
                # Tool results → individual tool messages
                for tr in tool_results:
                    result.append(tr)
            else:
                # Assistant message with possible tool calls
                msg: dict = {"role": role, "content": "\n".join(text_parts) if text_parts else None}
                if tool_calls:
                    msg["tool_calls"] = tool_calls
                result.append(msg)

        return result


# ── Provider factory ────────────────────────────────────

_provider: LLMProvider | None = None


def get_provider() -> LLMProvider:
    """Return the configured LLM provider, creating it on first call."""
    global _provider
    if _provider is not None:
        return _provider

    provider_name = os.getenv("LLM_PROVIDER", "anthropic").lower()
    log = logger.get()

    if provider_name in ("anthropic", "claude"):
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set in .env")
        _provider = AnthropicProvider(api_key=api_key)
        log.info(f"LLM Provider: Anthropic (Claude)")

    elif provider_name in ("deepseek", "openai", "openai_compatible"):
        api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            raise RuntimeError(
                "Set DEEPSEEK_API_KEY or OPENAI_API_KEY in .env, "
                "or set LLM_PROVIDER=anthropic and provide ANTHROPIC_API_KEY."
            )
        # Auto-detect base_url by provider name
        default_urls = {
            "deepseek": "https://api.deepseek.com/v1",
            "openai": "https://api.openai.com/v1",
        }
        base_url = os.getenv("LLM_BASE_URL") or default_urls.get(provider_name, "https://api.deepseek.com/v1")
        _provider = OpenAICompatibleProvider(api_key=api_key, base_url=base_url)
        log.info(f"LLM Provider: OpenAI-compatible ({provider_name}) → {base_url}")

    else:
        raise RuntimeError(f"Unknown LLM_PROVIDER: {provider_name}. Use 'anthropic' or 'deepseek'.")

    return _provider
