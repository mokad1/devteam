"""Configuration loader — reads config.yaml and merges with environment variables."""

from pathlib import Path
import os
import yaml
from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"


def _load_yaml() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


_cfg = _load_yaml()


def get(path: str, default=None):
    """Get a config value by dot-separated path, e.g. 'agents.pm.model'."""
    node = _cfg
    for key in path.split("."):
        if isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return default
    return node


def workspace_dir() -> Path:
    rel = get("workspace.path", "src/workspace")
    return (PROJECT_ROOT / rel).resolve()


def ensure_workspace():
    d = workspace_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def model() -> str:
    """Default model — from LLM_MODEL env var or config.yaml agents.*.model."""
    env_model = os.getenv("LLM_MODEL", "")
    if env_model:
        return env_model
    # Guess based on provider
    provider = os.getenv("LLM_PROVIDER", "anthropic").lower()
    if provider in ("deepseek",):
        return "deepseek-chat"
    return "claude-sonnet-4-6"
