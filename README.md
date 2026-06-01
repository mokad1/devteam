# 🤖 DevTeam — Multi-Agent Software Development Team

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![LLM](https://img.shields.io/badge/LLM-DeepSeek%20%7C%20Claude%20%7C%20GPT-orange)]()

**4 个 AI Agent 自动协作：你说需求，它产出代码 + 审查报告 + 测试。**

A production-grade multi-agent collaboration system where four specialized AI agents
work together in a structured pipeline to design, implement, review, and test software.

## Architecture

```
┌──────────────┐
│   👤 User     │  "Build a REST API for a todo list"
└──────┬───────┘
       │ task
       ▼
┌──────────────────────────────────────────────────────┐
│                 ⚙️  Orchestrator                      │
│                                                      │
│  ┌─────────┐   ┌──────────┐   ┌──────────┐   ┌────┐ │
│  │ 📋 PM   │──▶│ 🔧 Dev   │──▶│ 🔍 Review│──▶│ 🧪 │ │
│  │  spec   │   │  code    │   │  review  │   │ QA │ │
│  └─────────┘   └──────────┘   └──────────┘   └────┘ │
│                      ▲              │          │     │
│                      │    fix loop  │          │     │
│                      └──────────────┘          │     │
│                      ▲                         │     │
│                      │        fix loop         │     │
│                      └─────────────────────────┘     │
│                                                      │
│  Shared Workspace (filesystem)                       │
│  ├── spec.md        ← PM writes                      │
│  ├── *.py / *.js    ← Developer writes                │
│  ├── review.md      ← Reviewer writes                │
│  └── test_report.md ← QA writes                      │
└──────────────────────────────────────────────────────┘
```

## Agent Roles

| Agent | Role | Produces |
|-------|------|----------|
| 📋 **PM** | Product Manager | `spec.md` — technical specification with functional requirements, constraints, edge cases, acceptance criteria |
| 🔧 **Developer** | Software Engineer | Implementation files — complete, production-quality code |
| 🔍 **Reviewer** | Code Reviewer | `review.md` — correctness, security, spec-compliance audit |
| 🧪 **QA** | Test Engineer | Test files + `test_report.md` — happy path, edge cases, acceptance verification |

## Pipeline

1. **PM** analyzes the task and produces a specification
2. **Developer** reads the spec and implements all code
3. **Reviewer** audits the code against the spec; if issues found, **Developer** fixes them (up to 2 loops)
4. **QA** writes and runs tests; if failures found, **Developer** fixes them (up to 2 loops)
5. Final report is saved as JSON in `logs/`

Each agent communicates structured handoff data to the next, with full context preservation.

## Quick Start

### 1. Install

```bash
cd devteam
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
# Edit .env and add your Anthropic API key:
# ANTHROPIC_API_KEY=sk-ant-...
```

### 3. Run

```bash
# Single-line task
python -m src.main "Build a Python CLI tool that counts lines of code in a directory"

# From a file
python -m src.main --file examples/build_calculator.md

# Interactive mode
python -m src.main --interactive
```

## Configuration

Edit `config.yaml` to customize:

- **Model per agent** — use different Claude models for different roles (e.g., Haiku for PM, Sonnet for Developer)
- **Temperature** — control creativity per agent
- **Loop limits** — max review→fix and test→fix cycles
- **Logging** — level, file output

## Project Structure

```
devteam/
├── config.yaml              # Pipeline & agent configuration
├── requirements.txt
├── .env.example
├── README.md
├── examples/
│   └── build_calculator.md  # Example task
├── src/
│   ├── main.py              # CLI entry point
│   ├── orchestrator.py      # Pipeline coordinator
│   ├── agents/
│   │   ├── base.py          # Base agent (Anthropic SDK, tool-use loop)
│   │   ├── pm_agent.py      # Product Manager
│   │   ├── dev_agent.py     # Developer
│   │   ├── reviewer_agent.py # Code Reviewer
│   │   └── qa_agent.py      # QA Engineer
│   ├── tools/
│   │   └── __init__.py
│   ├── utils/
│   │   ├── config.py        # YAML + env config loader
│   │   └── logger.py        # Structured logging (Rich)
│   └── workspace/           # Shared file system for agent collaboration
└── logs/                    # Pipeline run reports (JSON) + session logs
```

## Key Design Decisions

### Tool-based inter-agent communication

Agents don't call each other directly. They communicate through:
- **Handoff protocol** — structured JSON passed via the orchestrator
- **Shared workspace** — files on disk as persistent artifacts
- **Orchestrator mediation** — the orchestrator decides when to loop back vs. proceed

This design means agents are fully decoupled — each can run on a different model,
a different machine, or even be replaced with a different implementation.

### Review and QA loops

Rather than a linear pipe, the orchestrator supports feedback loops:

```
Dev → Reviewer → (issues?) → Dev → Reviewer → (clean?) → QA
                                              QA → (failures?) → Dev → QA
```

The loop limits (`max_review_loops`, `max_qa_loops` in config.yaml) prevent infinite cycles.

### Shared workspace as ground truth

The filesystem is the single source of truth. Each agent reads what previous agents wrote
and writes its own artifacts. This is simple, debuggable, and doesn't require a vector
database or message broker.

### Streaming visibility

All agent output streams to the console in real time, prefixed with the agent's emoji
and name, so you can watch the collaboration unfold.

## Example Output

Running `python -m src.main "Build a Flask API with /health and /users endpoints"`:

```
[📋 pm] Analyzing requirement...
[📋 pm] wrote → spec.md
[📋 pm] handoff → success | artifacts: ['spec.md']
──▶ Stage: developer
[🔧 dev] Reading spec.md...
[🔧 dev] wrote → app.py
[🔧 dev] wrote → requirements.txt
[🔧 dev] handoff → success | artifacts: ['app.py', 'requirements.txt']
──▶ Stage: reviewer (pass 1)
[🔍 reviewer] Reading spec.md, app.py...
[🔍 reviewer] wrote → review.md
[🔍 reviewer] handoff → success | summary: APPROVED
──▶ Stage: qa (pass 1)
[🧪 qa] Reading spec.md, app.py...
[🧪 qa] wrote → test_app.py
[🧪 qa] run_command → pytest test_app.py ... 7 passed
[🧪 qa] handoff → success | artifacts: ['test_app.py', 'test_report.md']
============================================================
  Pipeline Complete  —  SUCCESS
  Task: Build a Flask API with /health and /users endpoints
  Duration: 48.3s
  Stages: 4
  ✅ pm               6.2s  → success
  ✅ developer        18.1s  → success
  ✅ reviewer (pass 1) 12.4s → success
  ✅ qa (pass 1)      11.6s  → success
============================================================
```

## Advanced Usage

### Using different models per agent

In `config.yaml`:

```yaml
agents:
  pm:
    model: claude-haiku-4-5      # Fast, cheap for spec writing
  developer:
    model: claude-sonnet-4-6     # Strong reasoning for code
  reviewer:
    model: claude-sonnet-4-6     # Thorough review
  qa:
    model: claude-haiku-4-5      # Fast for test generation
```

### Custom workspace

```bash
python -m src.main --workspace /tmp/my-project "Build a React counter component"
```

## Requirements

- Python 3.10+
- Anthropic API key
- Dependencies: `anthropic`, `python-dotenv`, `pyyaml`, `rich`

## License

MIT
