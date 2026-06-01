"""
Orchestrator — the central coordinator that runs the multi-agent pipeline.

Pipeline:
  PM (spec) → Developer (code) → Reviewer (review) → Developer (fix) → QA (test)
                                                ↑___________________________|
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .agents.base import AgentContext, HandoffResult
from .agents.pm_agent import PMAgent
from .agents.dev_agent import DeveloperAgent
from .agents.reviewer_agent import ReviewerAgent
from .agents.qa_agent import QAAgent
from .utils import config, logger


@dataclass
class StageResult:
    """Record of a single stage execution."""
    agent: str
    handoff: HandoffResult
    started_at: str
    finished_at: str
    duration_sec: float


@dataclass
class PipelineResult:
    """Complete result of a pipeline run."""
    task: str
    stages: list[StageResult] = field(default_factory=list)
    final_status: str = "unknown"
    total_duration_sec: float = 0.0
    artifacts: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            "=" * 60,
            f"  Pipeline Complete  —  {self.final_status.upper()}",
            f"  Task: {self.task[:100]}",
            f"  Duration: {self.total_duration_sec:.1f}s",
            f"  Stages: {len(self.stages)}",
            "─" * 60,
        ]
        for s in self.stages:
            icon = {"success": "✅", "needs_clarification": "⚠️", "blocked": "❌"}.get(
                s.handoff.status, "❓"
            )
            lines.append(
                f"  {icon} {s.agent:12s}  {s.duration_sec:5.1f}s  → {s.handoff.status}"
            )
        lines.append("─" * 60)
        if self.artifacts:
            lines.append(f"  Artifacts: {', '.join(self.artifacts)}")
        lines.append("=" * 60)
        return "\n".join(lines)


class Orchestrator:
    """Manages the complete multi-agent development workflow."""

    def __init__(self):
        self._pm = PMAgent()
        self._dev = DeveloperAgent()
        self._reviewer = ReviewerAgent()
        self._qa = QAAgent()
        self._max_review_loops = config.get("orchestrator.max_review_loops", 2)
        self._max_qa_loops = config.get("orchestrator.max_qa_loops", 2)

    def run(self, task: str) -> PipelineResult:
        """
        Execute the full pipeline for a given task.

        Args:
            task: A natural-language description of what to build.

        Returns:
            PipelineResult with full stage history and final status.
        """
        result = PipelineResult(task=task)
        t_start = time.time()

        log = logger.get()
        log.info("╔" + "═" * 58 + "╗")
        log.info(f"║  PIPELINE START — {task[:48]:48s} ║")
        log.info("╚" + "═" * 58 + "╝")

        # ── Stage 1: PM ─────────────────────────────────
        pm_result = self._run_stage(
            agent=self._pm,
            agent_name="pm",
            ctx=AgentContext(task=task),
        )
        result.stages.append(pm_result)

        if pm_result.handoff.status == "blocked":
            result.final_status = "blocked_at_pm"
            result.total_duration_sec = time.time() - t_start
            return result

        if pm_result.handoff.status == "needs_clarification":
            log.warning("PM needs clarification — cannot proceed automatically.")
            log.warning(f"PM notes: {pm_result.handoff.notes_for_next}")
            result.final_status = "needs_clarification"
            result.total_duration_sec = time.time() - t_start
            return result

        # ── Stage 2: Developer (initial implementation) ──
        dev_result = self._run_stage(
            agent=self._dev,
            agent_name="developer",
            ctx=AgentContext(
                task="Implement the code according to the specification.",
                previous_handoff=pm_result.handoff,
            ),
        )
        result.stages.append(dev_result)

        # ── Stage 3: Review → Fix loop ───────────────────
        current_dev_handoff = dev_result.handoff
        review_passed = False

        for loop in range(1, self._max_review_loops + 1):
            review_result = self._run_stage(
                agent=self._reviewer,
                agent_name=f"reviewer (pass {loop})",
                ctx=AgentContext(
                    task="Review the implementation against the specification. "
                          "Check for correctness, security, edge cases, and spec compliance.",
                    previous_handoff=current_dev_handoff,
                ),
            )
            result.stages.append(review_result)

            if review_result.handoff.status == "success":
                review_passed = True
                log.info(f"✅ Review passed on pass {loop}")
                break

            # Reviewer requested changes — send back to Developer
            log.info(f"⚠️  Reviewer requested changes (pass {loop}) — sending back to Developer")
            fix_result = self._run_stage(
                agent=self._dev,
                agent_name=f"developer (fix pass {loop})",
                ctx=AgentContext(
                    task="Fix the issues identified in the code review. Read review.md "
                          "for the detailed list of issues. Address every critical issue.",
                    previous_handoff=review_result.handoff,
                ),
            )
            result.stages.append(fix_result)
            current_dev_handoff = fix_result.handoff

        if not review_passed:
            log.warning("Review loop exhausted — proceeding to QA with remaining issues")

        # ── Stage 4: QA → Fix loop ───────────────────────
        qa_passed = False

        for loop in range(1, self._max_qa_loops + 1):
            qa_result = self._run_stage(
                agent=self._qa,
                agent_name=f"qa (pass {loop})",
                ctx=AgentContext(
                    task="Write and run tests to verify the implementation. "
                          "Cover happy path, edge cases, and acceptance criteria from the spec.",
                    previous_handoff=current_dev_handoff,
                ),
            )
            result.stages.append(qa_result)

            if qa_result.handoff.status == "success":
                qa_passed = True
                log.info(f"✅ QA passed on pass {loop}")
                break

            # QA found failures — send back to Developer
            log.info(f"⚠️  QA found test failures (pass {loop}) — sending back to Developer")
            fix_result = self._run_stage(
                agent=self._dev,
                agent_name=f"developer (qa fix pass {loop})",
                ctx=AgentContext(
                    task="Fix the implementation so that all tests pass. Read test_report.md "
                          "for the detailed list of failures. Make the minimal changes needed.",
                    previous_handoff=qa_result.handoff,
                ),
            )
            result.stages.append(fix_result)
            current_dev_handoff = fix_result.handoff

        # ── Finalize ─────────────────────────────────────
        result.total_duration_sec = time.time() - t_start

        # Collect all artifacts across all stages
        seen = set()
        for s in result.stages:
            for a in s.handoff.artifacts:
                if a not in seen:
                    seen.add(a)
                    result.artifacts.append(a)

        if pm_result.handoff.status == "success" and review_passed and qa_passed:
            result.final_status = "success"
        elif review_passed and qa_passed:
            result.final_status = "success_with_warnings"
        else:
            result.final_status = "completed_with_issues"

        log.info(result.summary())
        return result

    def _run_stage(
        self, agent, agent_name: str, ctx: AgentContext
    ) -> StageResult:
        """Run a single agent stage and return timing info."""
        log = logger.get()
        log.info(f"──▶ Stage: {agent_name}")

        started_at = datetime.now().isoformat(timespec="seconds")
        t0 = time.time()
        handoff = agent.run(ctx)
        duration = time.time() - t0
        finished_at = datetime.now().isoformat(timespec="seconds")

        return StageResult(
            agent=agent_name,
            handoff=handoff,
            started_at=started_at,
            finished_at=finished_at,
            duration_sec=duration,
        )

    def save_run_report(self, result: PipelineResult, path: str | None = None):
        """Save a detailed JSON report of the pipeline run."""
        if path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = f"logs/pipeline_{ts}.json"

        report = {
            "task": result.task,
            "final_status": result.final_status,
            "total_duration_sec": round(result.total_duration_sec, 2),
            "artifacts": result.artifacts,
            "stages": []
        }
        for s in result.stages:
            report["stages"].append({
                "agent": s.agent,
                "status": s.handoff.status,
                "summary": s.handoff.summary,
                "artifacts": s.handoff.artifacts,
                "notes": s.handoff.notes_for_next,
                "duration_sec": round(s.duration_sec, 2),
                "started_at": s.started_at,
                "finished_at": s.finished_at,
            })

        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.get().info(f"Run report saved → {out_path}")
