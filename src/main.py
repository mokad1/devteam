#!/usr/bin/env python3
"""
DevTeam — Multi-Agent Software Development Team
================================================

Usage:
    python -m src.main "Build a REST API for a todo list app"
    python -m src.main --file path/to/task.md
    python -m src.main --interactive
"""

import argparse
import os
import sys
from pathlib import Path

# Fix Windows console encoding for emoji
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from .utils import config, logger
from .orchestrator import Orchestrator

BANNER = r"""
  ╔══════════════════════════════════════════════╗
  ║  ██████╗ ███████╗██╗   ██╗████████╗███████╗ █████╗ ███╗   ███╗  ║
  ║  ██╔══██╗██╔════╝██║   ██║╚══██╔══╝██╔════╝██╔══██╗████╗ ████║  ║
  ║  ██║  ██║█████╗  ██║   ██║   ██║   █████╗  ███████║██╔████╔██║  ║
  ║  ██║  ██║██╔══╝  ╚██╗ ██╔╝   ██║   ██╔══╝  ██╔══██║██║╚██╔╝██║  ║
  ║  ██████╔╝███████╗ ╚████╔╝    ██║   ███████╗██║  ██║██║ ╚═╝ ██║  ║
  ║  ╚═════╝ ╚══════╝  ╚═══╝     ╚═╝   ╚══════╝╚═╝  ╚═╝╚═╝     ╚═╝  ║
  ║          Multi-Agent Software Development Team            v1.0  ║
  ╚══════════════════════════════════════════════════════════════════╝
"""


def main():
    parser = argparse.ArgumentParser(
        description="DevTeam — Multi-Agent Software Development Team",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m src.main "Create a Flask API with /health and /users endpoints"
  python -m src.main --file examples/build_calculator.md
  python -m src.main --interactive
        """,
    )
    parser.add_argument(
        "task", nargs="?", type=str, default=None,
        help="Natural language description of what to build."
    )
    parser.add_argument(
        "--file", "-f", type=str, default=None,
        help="Read task from a markdown file."
    )
    parser.add_argument(
        "--interactive", "-i", action="store_true",
        help="Enter interactive mode to describe your task."
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Enable DEBUG-level logging."
    )
    parser.add_argument(
        "--workspace", "-w", type=str, default=None,
        help="Override workspace directory for this run."
    )

    args = parser.parse_args()

    # Setup logging
    log_level = "DEBUG" if args.verbose else config.get("logging.level", "INFO")
    log_file = config.get("logging.file", "logs/session.log")
    logger.setup(log_level=log_level, log_file=log_file)

    # Print banner
    print(BANNER)

    # Check API key
    provider = os.getenv("LLM_PROVIDER", "anthropic").lower()
    key_vars = {
        "anthropic": "ANTHROPIC_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
        "openai": "OPENAI_API_KEY",
    }
    key_var = key_vars.get(provider)
    if not key_var or not os.getenv(key_var):
        print(f"\n[!] {key_var} not set in .env!")
        print("   1. Copy .env.example to .env")
        print(f"   2. Set LLM_PROVIDER={provider} and add your API key")
        print("   3. Run: pip install -r requirements.txt\n")
        sys.exit(1)

    # Resolve task
    task = None

    if args.file:
        file_path = Path(args.file)
        if not file_path.exists():
            print(f"[X] File not found: {args.file}")
            sys.exit(1)
        task = file_path.read_text(encoding="utf-8").strip()
        print(f"\n[>] Task loaded from {args.file}")
    elif args.task:
        task = args.task
    elif args.interactive:
        print("\n[?] Describe what you want to build (type END on a new line to finish):\n")
        lines = []
        while True:
            try:
                line = input()
                if line.strip() == "END":
                    break
                lines.append(line)
            except (EOFError, KeyboardInterrupt):
                break
        task = "\n".join(lines).strip()
        if not task:
            print("No task provided. Exiting.")
            sys.exit(0)
    else:
        parser.print_help()
        sys.exit(1)

    if not task:
        print("[X] Task is empty.")
        sys.exit(1)

    print(f"\n[>] Task:\n{task[:200]}{'...' if len(task) > 200 else ''}\n")

    # Override workspace if requested
    if args.workspace:
        os.environ["DEVTEAM_WORKSPACE"] = args.workspace

    # Run pipeline
    orch = Orchestrator()
    result = orch.run(task)

    # Save report
    orch.save_run_report(result)

    # Final output
    status_icon = "[OK]" if result.final_status == "success" else "[!]"
    print(f"\n{status_icon} Final status: {result.final_status}")
    artifacts_str = ", ".join(result.artifacts) if result.artifacts else "(none)"
    print(f"[#] Artifacts produced: {artifacts_str}")

    if result.final_status == "success":
        sys.exit(0)
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
