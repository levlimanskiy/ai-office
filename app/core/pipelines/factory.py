"""Pipeline factory (PLAN.md §8).

Builds the right pipeline from a release config:
  pipeline: baseline   -> BaselinePipeline
  pipeline: structured -> StructuredPipeline (components a-i from config)
"""

from __future__ import annotations

from app.core.llm.base import LLMClient
from app.core.pipelines.baseline import BaselinePipeline
from app.core.pipelines.structured import StructuredPipeline


def build_pipeline(cfg: dict, client: LLMClient):
    """Return an IntakePipeline for the release config `cfg`."""
    kind = cfg.get("pipeline", "baseline")
    prompt_dir = cfg.get("prompt", {}).get("dir", "prompts/v1")
    options = cfg.get("options", {})
    if kind == "structured":
        return StructuredPipeline(
            client,
            prompt_dir=prompt_dir,
            options=options,
            components=cfg.get("components", {}),
            input_cfg=cfg.get("input", {}),
            repair_cfg=cfg.get("repair", {}),
            validation_cfg=cfg.get("validation", {}),
        )
    if kind == "baseline":
        return BaselinePipeline(client, prompt_dir=prompt_dir, options=options)
    raise ValueError(f"unknown pipeline kind: {kind!r}")
