"""Pipeline contract (PLAN.md §8).

Every release pipeline implements `IntakePipeline.run(text) -> IntakeResult`.
Built from a release config by `factory.py`. P3 ships the baseline; P5 adds the
structured (V2) pipeline.

`PipelineTrace` carries the per-case reliability/grounding signals that the
metrics need but that do not belong on the API-level `IntakeResult`. Pipelines
expose it as `last_trace` after each `run()` (the eval harness is sequential,
so the attribute is safe).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.schemas import IntakeResult


@dataclass
class PipelineTrace:
    """Per-case pipeline trace (PLAN.md §10.1 reliability + grounding)."""

    first_pass_valid: bool = True
    final_valid: bool = True
    repaired: bool = False
    context_overflow: bool = False
    truncated: bool = False
    # grounding (component h): non-null values kept vs found in the source
    grounded_values: int = 0
    total_nonnull_values: int = 0
    llm_calls: int = 1


class IntakePipeline(Protocol):
    last_trace: PipelineTrace

    def run(self, text: str) -> IntakeResult:
        """Route + extract for one document. Never raises on bad model output."""
        ...
