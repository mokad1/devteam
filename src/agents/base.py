"""
Base agent class — provider-agnostic. Works with Anthropic, DeepSeek, or any
OpenAI-compatible API via the LLM provider abstraction layer.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

from ..llm.providers import get_provider, SHARED_TOOLS_ANTHROPIC, NormalizedResponse
from ..utils import config, logger


@dataclass
class HandoffResult:
    """Structured output produced when an agent calls the handoff tool."""
    status: str
    summary: str
    artifacts: list[str]
    notes_for_next: str
    raw_messages: list[dict] = field(default_factory=list)


@dataclass
class AgentContext:
    """Context passed to an agent at invocation time."""
    task: str
    previous_handoff: HandoffResult | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class BaseAgent(ABC):
    """Abstract base for all specialized agents — provider-agnostic."""

    name: str = "base"
    role_emoji: str = "🤖"

    # ── Subclass overrides ──────────────────────────────

    @property
    @abstractmethod
    def system_prompt(self) -> str:
        ...

    @property
    def model(self) -> str:
        m = config.get(f"agents.{self.name}.model")
        return m if m else config.model()

    @property
    def max_tokens(self) -> int:
        return config.get(f"agents.{self.name}.max_tokens", 4096)

    @property
    def temperature(self) -> float:
        return config.get(f"agents.{self.name}.temperature", 0.3)

    # ── Core run loop ───────────────────────────────────

    def run(self, ctx: AgentContext) -> HandoffResult:
        messages: list[dict] = self._build_initial_messages(ctx)
        provider = get_provider()
        log = logger.get()
        log.info(f"[{self.role_emoji} {self.name}] starting — {ctx.task[:80]}...")

        loop_count = 0
        max_loops = 15

        while loop_count < max_loops:
            loop_count += 1

            # Inject handoff nudge after 8 and 12 tool calls
            if loop_count in (8, 12):
                messages.append({
                    "role": "user",
                    "content": (
                        f"[SYSTEM REMINDER] You have made {loop_count} tool calls. "
                        "If you have completed your core task, call `handoff` NOW. "
                        "Do not run additional verification or write helper scripts. "
                        "Hand off to the next agent."
                    )
                })

            response = self._call_api(messages, provider)

            self._emit(response.text)

            if not response.tool_calls:
                messages.append({"role": "assistant", "content": response.text})
                messages.append({
                    "role": "user",
                    "content": "Please use one of your available tools to make progress, "
                               "or call `handoff` if you have completed your work."
                })
                continue

            # Build assistant content blocks + execute tools
            assistant_content: list[dict] = []
            tool_results: list[dict] = []

            if response.text:
                assistant_content.append({"type": "text", "text": response.text})

            for tc in response.tool_calls:
                assistant_content.append({
                    "type": "tool_use",
                    "id": tc.id,
                    "name": tc.name,
                    "input": tc.input,
                })
                result = self._execute_tool(tc.name, tc.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tc.id,
                    "content": result,
                })

                if tc.name == "handoff":
                    handoff = HandoffResult(
                        status=tc.input.get("status", "success"),
                        summary=tc.input.get("summary", ""),
                        artifacts=tc.input.get("artifacts", []),
                        notes_for_next=tc.input.get("notes_for_next", ""),
                        raw_messages=messages,
                    )
                    log.info(
                        f"[{self.role_emoji} {self.name}] handoff → {handoff.status} | "
                        f"artifacts: {handoff.artifacts}"
                    )
                    return handoff

            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": tool_results})

        logger.get().error(f"[{self.role_emoji} {self.name}] hit max loops ({max_loops})")
        return HandoffResult(
            status="blocked",
            summary="Agent exceeded the maximum number of tool-call iterations.",
            artifacts=[],
            notes_for_next="Agent loop exhausted; results may be incomplete."
        )

    # ── API call ────────────────────────────────────────

    def _call_api(self, messages: list[dict], provider) -> NormalizedResponse:
        return provider.create_message(
            model=self.model,
            messages=messages,
            tools=SHARED_TOOLS_ANTHROPIC,
            system_prompt=self.system_prompt,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )

    # ── Message construction ────────────────────────────

    def _build_initial_messages(self, ctx: AgentContext) -> list[dict]:
        parts = [f"## Your Task\n\n{ctx.task}"]

        if ctx.previous_handoff:
            ph = ctx.previous_handoff
            parts.append(
                f"\n\n## Handoff from Previous Agent\n\n"
                f"**Status:** {ph.status}\n"
                f"**Summary:** {ph.summary}\n"
                f"**Notes for you:** {ph.notes_for_next}\n"
                f"**Files available:** {', '.join(ph.artifacts) if ph.artifacts else '(none)'}"
            )

        if ctx.extra:
            parts.append(f"\n\n## Additional Context\n\n```json\n{json.dumps(ctx.extra, indent=2)}\n```")

        parts.append(
            "\n\n## Instructions\n"
            "Use the available tools to complete your task. "
            "When you are finished (success or blocked), call the `handoff` tool "
            "with a clear summary and any notes for the next agent."
        )

        return [{"role": "user", "content": "\n\n".join(parts)}]

    # ── Tool dispatch ───────────────────────────────────

    def _execute_tool(self, name: str, inputs: dict) -> str:
        handler: Callable[[dict], str] = getattr(self, f"_tool_{name}", None)
        if handler is None:
            handler = self._default_tool_handler
        try:
            return handler(inputs)
        except Exception as e:
            return f"Tool error: {e}"

    def _default_tool_handler(self, inputs: dict) -> str:
        return f"Unknown tool: {inputs}"

    # ── Tool implementations ────────────────────────────

    def _tool_read_file(self, inputs: dict) -> str:
        ws = config.ensure_workspace()
        file_path = (ws / inputs["path"]).resolve()
        if not str(file_path).startswith(str(ws)):
            return "Error: path escapes workspace."
        if not file_path.exists():
            return f"Error: file not found — {inputs['path']}"
        max_kb = config.get("workspace.max_file_size_kb", 200)
        if file_path.stat().st_size > max_kb * 1024:
            return f"Error: file exceeds {max_kb} KB limit."
        return file_path.read_text(encoding="utf-8", errors="replace")

    def _tool_write_file(self, inputs: dict) -> str:
        ws = config.ensure_workspace()
        file_path = (ws / inputs["path"]).resolve()
        if not str(file_path).startswith(str(ws)):
            return "Error: path escapes workspace."
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(inputs["content"], encoding="utf-8")
        logger.get().info(f"[{self.role_emoji} {self.name}] wrote → {inputs['path']}")
        return f"OK — wrote {len(inputs['content'])} bytes to {inputs['path']}"

    def _tool_list_files(self, inputs: dict) -> str:
        ws = config.ensure_workspace()
        target = (ws / inputs["path"]).resolve()
        if not str(target).startswith(str(ws)):
            return "Error: path escapes workspace."
        if not target.exists():
            return f"Error: directory not found — {inputs['path']}"
        lines = []
        for p in sorted(target.iterdir()):
            kind = "DIR" if p.is_dir() else "FILE"
            size = p.stat().st_size if p.is_file() else 0
            label = f"{p.relative_to(ws)}/" if p.is_dir() else f"{p.relative_to(ws)}  ({size:,} B)"
            lines.append(f"  [{kind}] {label}")
        return "\n".join(lines) if lines else "(empty)"

    @staticmethod
    def _tool_search_code(inputs: dict) -> str:
        import re
        ws = config.ensure_workspace()
        target = (ws / inputs["path"]).resolve()
        if not target.exists():
            return f"Error: path not found — {inputs['path']}"
        pattern = re.compile(inputs["pattern"])
        results = []
        paths = list(target.rglob("*.py")) + list(target.rglob("*.js")) + \
                list(target.rglob("*.ts")) + list(target.rglob("*.html"))
        for fp in paths[:50]:
            try:
                for i, line in enumerate(fp.read_text(errors="replace").splitlines(), 1):
                    if pattern.search(line):
                        results.append(f"  {fp.relative_to(ws)}:{i}: {line.strip()[:120]}")
                        if len(results) >= 30:
                            break
            except Exception:
                pass
            if len(results) >= 30:
                break
        return "\n".join(results) if results else "(no matches)"

    def _tool_run_command(self, inputs: dict) -> str:
        import subprocess
        ws = config.ensure_workspace()
        try:
            result = subprocess.run(
                inputs["command"], shell=True, cwd=str(ws),
                capture_output=True, text=True, timeout=60,
                encoding="utf-8", errors="replace",
            )
            out = result.stdout.strip()
            err = result.stderr.strip()
            parts = [f"exit code: {result.returncode}"]
            if out:
                parts.append(f"stdout:\n{out[:3000]}")
            if err:
                parts.append(f"stderr:\n{err[:3000]}")
            return "\n".join(parts)
        except subprocess.TimeoutExpired:
            return "Error: command timed out (60s)"

    # ── Output ──────────────────────────────────────────

    def _emit(self, text: str):
        if not text:
            return
        prefix = f"[{self.role_emoji} {self.name}]"
        for line in text.split("\n"):
            stripped = line.strip()
            if stripped:
                logger.get().info(f"{prefix} {stripped[:200]}")
