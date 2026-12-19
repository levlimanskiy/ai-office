from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.schemas import IntakeResult


@dataclass
class PipelineTrace:

    first_pass_valid: bool = True
    final_valid: bool = True
    repaired: bool = False
    context_overflow: bool = False
    truncated: bool = False
    grounded_values: int = 0
    total_nonnull_values: int = 0
    llm_calls: int = 1


class IntakePipeline(Protocol):
    last_trace: PipelineTrace

    def run(self, text: str) -> IntakeResult:
        ...
