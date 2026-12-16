"""MLflow pyfunc release bundle (PLAN.md §11, P7).

`IntakePyfunc` is the `python_model` logged with `mlflow.pyfunc.log_model`. It
carries the release config + prompts + schema + taxonomy as artifacts; on load it
builds the real pipeline, so a logged version is self-contained and testable with
`FakeClient` (no Ollama, no GPU).

The pipeline's `prompt_dir` is a CWD-relative path in the release config; when the
bundle is loaded from MLflow the prompts live in the bundle's artifact dir, so
`predict` overrides `prompt.dir` to point there.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import mlflow.pyfunc as _pyfunc
import yaml

from app.core.llm.base import LLMClient
from app.core.llm.fake_client import FakeClient
from app.core.llm.ollama_client import OllamaClient
from app.core.pipelines.factory import build_pipeline

ARTIFACT_CONFIG = "release_config.yaml"
ARTIFACT_PROMPTS = "prompts"
ARTIFACT_SCHEMA = "schema.json"
ARTIFACT_TAXONOMY = "taxonomy.yaml"


def _build_client(cfg: dict[str, Any]) -> LLMClient:
    model_name = cfg["model"]["name"]
    if os.environ.get("LLM_BACKEND") == "fake":
        return FakeClient()
    to = cfg.get("timeouts", {})
    return OllamaClient(
        model_name,
        base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        connect_s=to.get("connect_s", 3.0),
        request_s=to.get("request_s", 90.0),
        think=cfg.get("think"),
    )


class IntakePyfunc(_pyfunc.PythonModel):
    """A logged release: config + prompts + schema + taxonomy -> runnable pipeline."""

    def __init__(self, release_config: dict[str, Any] | None = None) -> None:
        super().__init__()
        self._cfg = release_config
        self._prompt_dir: Path | None = None

    # -- mlflow.pyfunc.PythonModel interface -----------------------------------
    def load_context(self, context: Any) -> None:
        artifacts = getattr(context, "artifacts", None) or {}
        if self._cfg is None and ARTIFACT_CONFIG in artifacts:
            self._cfg = yaml.safe_load(Path(artifacts[ARTIFACT_CONFIG]).read_text(encoding="utf-8"))
        if ARTIFACT_PROMPTS in artifacts:
            self._prompt_dir = Path(artifacts[ARTIFACT_PROMPTS])
        if self._cfg is None:
            raise ValueError("IntakePyfunc has no release config (missing artifact)")

    def predict(self, context: Any, model_input: Any, params: Any = None) -> dict[str, Any]:
        if self._cfg is None:
            raise ValueError("IntakePyfunc.predict called before load_context")
        text = model_input["text"] if isinstance(model_input, dict) else str(model_input)
        cfg = copy.deepcopy(self._cfg)
        if self._prompt_dir is not None:
            cfg.setdefault("prompt", {})["dir"] = str(self._prompt_dir)
        pipeline = build_pipeline(cfg, _build_client(cfg))
        result = pipeline.run(text)
        return {
            "doc_type": result.doc_type.value,
            "department": result.department.value,
            "metadata": result.metadata.model_dump(),
            "needs_review": result.needs_review,
            "review_reasons": [r.value for r in result.review_reasons],
        }

    # -- direct (non-MLflow) use, e.g. tests -----------------------------------
    def run(self, text: str) -> dict[str, Any]:
        """Build the pipeline and run one document without an MLflow context."""
        if self._cfg is None:
            raise ValueError("IntakePyfunc.run called with no release config")
        return self.predict(None, text)
