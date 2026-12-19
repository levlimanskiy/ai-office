"""monitoring/report.py — отчёт по операционным сигналам

Читает logs/requests.jsonl (последние --window запросов) и считает
сигналы, каждый со статусом ok|warn|critical, плюс операционную сводку
(число запросов, доля ошибок по error_code, latency p50/p95 по релизам,
средние токены, доли review/repair/truncation/overflow, микс отделов,
распределение длины входа). Пишет artifacts/monitoring/summary_<ts>.{json,md}

Только CPU: читает лог запросов + eval-метрики активного релиза +
reference-распределения dev/eval. Без LLM, без GPU, без сети

Сигналы «vs. eval reference» (latency p95 ratio, delta review-rate,
PSI длины входа, PSI микса отделов) требуют reference; если метрики
активного релиза недоступны, они пропускаются (никогда не проходят молча)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))



def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = q * (len(sorted_vals) - 1)
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def psi_numeric(
    observed: list[float], reference: list[float], bins: int = 10, eps: float = 1e-6
) -> float:
    if not observed or not reference:
        return 0.0
    ref_sorted = sorted(reference)
    edges = [_quantile(ref_sorted, i / bins) for i in range(1, bins)]

    def bucketize(vals: list[float]) -> list[int]:
        counts = [0] * bins
        for v in vals:
            b = 0
            while b < bins - 1 and v > edges[b]:
                b += 1
            counts[b] += 1
        return counts

    obs_counts = bucketize(observed)
    ref_counts = bucketize(reference)
    n_obs, n_ref = len(observed), len(reference)
    total = 0.0
    for o, r in zip(obs_counts, ref_counts, strict=False):
        po = max(o / n_obs, eps)
        pr = max(r / n_ref, eps)
        total += (po - pr) * math.log(po / pr)
    return total


def psi_categorical(
    observed: list[str], reference_counts: dict[str, int], eps: float = 1e-6
) -> float:
    n_obs = len(observed)
    n_ref = sum(reference_counts.values())
    if n_obs == 0 or n_ref == 0:
        return 0.0
    obs_counts = Counter(observed)
    cats = set(reference_counts) | set(obs_counts)
    total = 0.0
    for c in cats:
        po = max(obs_counts.get(c, 0) / n_obs, eps)
        pr = max(reference_counts.get(c, 0) / n_ref, eps)
        total += (po - pr) * math.log(po / pr)
    return total



def _has_reason(record: dict[str, Any], reasons: tuple[str, ...]) -> bool:
    rrs = record.get("review_reasons") or []
    return any(r in rrs for r in reasons)


def _signal(
    name: str, value: float, warn: float, critical: float, direction: str = "above"
) -> dict[str, Any]:
    if direction == "above":
        status = "critical" if value > critical else ("warn" if value > warn else "ok")
    else:
        status = "critical" if value < critical else ("warn" if value < warn else "ok")
    return {
        "signal": name, "value": round(value, 6),
        "warn": warn, "critical": critical, "status": status,
    }


def compute_signals(
    records: list[dict], reference: dict[str, Any], thresholds: dict[str, Any]
) -> list[dict]:
    n = len(records)
    if n == 0:
        return []
    signals: list[dict] = []

    errors = sum(1 for r in records if (r.get("http_status") or 200) >= 500 or r.get("error_code"))
    t = thresholds["error_rate"]
    signals.append(_signal("error_rate", errors / n, t["warn"], t["critical"]))

    if reference.get("latency_p95_s"):
        lat = [r["latency_ms"] / 1000.0 for r in records if r.get("latency_ms") is not None]
        if lat:
            ratio = _quantile(sorted(lat), 0.95) / reference["latency_p95_s"]
            t = thresholds["latency_p95_ratio"]
            signals.append(_signal("latency_p95_ratio", ratio, t["warn"], t["critical"]))

    if reference.get("review_rate") is not None:
        review = sum(1 for r in records if r.get("needs_review")) / n
        delta_pp = (review - reference["review_rate"]) * 100.0
        t = thresholds["review_rate_delta_pp"]
        signals.append(_signal("review_rate_delta_pp", delta_pp, t["warn"], t["critical"]))

    tu = sum(1 for r in records if _has_reason(r, ("truncated_input", "ungrounded_field"))) / n
    t = thresholds["truncated_or_ungrounded_rate"]
    signals.append(_signal("truncated_or_ungrounded_rate", tu, t["warn"], t["critical"]))

    co = sum(1 for r in records if _has_reason(r, ("context_overflow",))) / n
    t = thresholds["context_overflow_rate"]
    signals.append(_signal("context_overflow_rate", co, t["warn"], t["critical"]))

    rep = sum(1 for r in records if r.get("repaired")) / n
    t = thresholds["repair_rate"]
    signals.append(_signal("repair_rate", rep, t["warn"], t["critical"]))

    if reference.get("input_length_ref"):
        obs = [r["input_chars"] for r in records if r.get("input_chars") is not None]
        p = psi_numeric(obs, reference["input_length_ref"])
        t = thresholds["input_length_psi"]
        signals.append(_signal("input_length_psi", p, t["warn"], t["critical"]))

    if reference.get("department_ref"):
        obs = [r["department"] for r in records if r.get("department")]
        p = psi_categorical(obs, reference["department_ref"])
        t = thresholds["department_mix_psi"]
        signals.append(_signal("department_mix_psi", p, t["warn"], t["critical"]))

    return signals


def summarize(records: list[dict]) -> dict[str, Any]:
    n = len(records)
    if n == 0:
        return {"requests": 0}
    err_by_code = Counter(r.get("error_code") for r in records if r.get("error_code"))
    by_release: dict[str, list[float]] = {}
    for r in records:
        rid = r.get("release_id") or "unknown"
        if r.get("latency_ms") is not None:
            by_release.setdefault(rid, []).append(r["latency_ms"] / 1000.0)
    latency_per_release = {
        rid: {"n": len(v), "p50_s": round(_quantile(sorted(v), 0.5), 4),
              "p95_s": round(_quantile(sorted(v), 0.95), 4)}
        for rid, v in sorted(by_release.items())
    }
    prompt = [r["prompt_tokens"] for r in records if r.get("prompt_tokens") is not None]
    completion = [r["completion_tokens"] for r in records if r.get("completion_tokens") is not None]
    lengths = [r["input_chars"] for r in records if r.get("input_chars") is not None]
    dept = Counter(r.get("department") for r in records if r.get("department"))
    return {
        "requests": n,
        "error_rate": sum(
            1 for r in records if (r.get("http_status") or 200) >= 500 or r.get("error_code")
        ) / n,
        "error_by_code": dict(err_by_code),
        "latency_per_release": latency_per_release,
        "mean_prompt_tokens": round(sum(prompt) / len(prompt), 2) if prompt else None,
        "mean_completion_tokens": (
            round(sum(completion) / len(completion), 2) if completion else None
        ),
        "review_rate": sum(1 for r in records if r.get("needs_review")) / n,
        "repair_rate": sum(1 for r in records if r.get("repaired")) / n,
        "truncated_input_rate": sum(1 for r in records if _has_reason(r, ("truncated_input",))) / n,
        "context_overflow_rate": sum(
            1 for r in records if _has_reason(r, ("context_overflow",))
        ) / n,
        "department_mix": dict(dept),
        "input_length": {
            "min": min(lengths) if lengths else None,
            "max": max(lengths) if lengths else None,
            "mean": round(sum(lengths) / len(lengths), 1) if lengths else None,
            "p50": round(_quantile(sorted(lengths), 0.5), 1) if lengths else None,
            "p95": round(_quantile(sorted(lengths), 0.95), 1) if lengths else None,
        },
    }


def overall_status(signals: list[dict]) -> str:
    statuses = {s["status"] for s in signals}
    if "critical" in statuses:
        return "critical"
    if "warn" in statuses:
        return "warn"
    return "ok"



def load_reference(repo: Path) -> dict[str, Any]:
    ref: dict[str, Any] = {}
    current = repo / "releases" / "current.json"
    if current.is_file():
        cur = json.loads(current.read_text(encoding="utf-8"))
        run_key = cur.get("run_key")
        if run_key:
            metrics_path = repo / "artifacts" / "runs" / run_key / "metrics.json"
            if metrics_path.is_file():
                m = json.loads(metrics_path.read_text(encoding="utf-8"))
                if m.get("latency_p95_s") is not None:
                    ref["latency_p95_s"] = m["latency_p95_s"]
                if m.get("automation_rate") is not None:
                    ref["review_rate"] = 1.0 - m["automation_rate"]
    lengths: list[int] = []
    depts: Counter[str] = Counter()
    for name in ("dev_v1.jsonl", "eval_v1.jsonl"):
        p = repo / "eval" / name
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            lengths.append(len(rec.get("text", "")))
            dept = (rec.get("expected") or {}).get("department")
            if dept:
                depts[dept] += 1
    if lengths:
        ref["input_length_ref"] = lengths
    if depts:
        ref["department_ref"] = dict(depts)
    return ref


def load_requests(path: Path, window: int | None = None) -> list[dict]:
    if not path.is_file():
        return []
    records = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if window is not None and window > 0:
        records = records[-window:]
    return records


def predict_only(records: list[dict]) -> list[dict]:
    if any(r.get("route") for r in records):
        return [r for r in records if r.get("route") == "/predict"]
    return records


def select_records(records: list[dict], window: int | None = None) -> list[dict]:
    records = predict_only(records)
    if window:
        records = records[-window:]
    return records



def render_md(report: dict[str, Any]) -> str:
    lines = [
        f"# Сводка мониторинга — {report['generated_at']}",
        "",
        f"- релиз: `{report['release_id']}`",
        f"- окно: {report['window']} запросов",
        f"- **итог: {report['overall']}**",
        "",
        "## Сигналы",
        "",
        "| сигнал | значение | warn | critical | статус |",
        "|---|---|---|---|---|",
    ]
    for s in report["signals"]:
        lines.append(
            f"| {s['signal']} | {s['value']} | {s['warn']} | {s['critical']} | **{s['status']}** |"
        )
    s = report["summary"]
    lines += ["", "## Сводка", ""]
    lines.append(f"- запросы: {s.get('requests')}")
    extra = f" (по кодам: {s['error_by_code']})" if s.get("error_by_code") else ""
    lines.append(f"- доля ошибок: {s.get('error_rate', 0):.3f}{extra}")
    for rid, v in (s.get("latency_per_release") or {}).items():
        lines.append(f"- latency `{rid}`: p50 {v['p50_s']}s, p95 {v['p95_s']}s (n={v['n']})")
    if s.get("mean_prompt_tokens") is not None:
        lines.append(
            f"- токены: средний промпт {s['mean_prompt_tokens']}, "
            f"средний ответ {s['mean_completion_tokens']}"
        )
    lines.append(f"- доля review: {s.get('review_rate', 0):.3f}")
    lines.append(f"- доля repair: {s.get('repair_rate', 0):.3f}")
    lines.append(f"- доля truncated_input: {s.get('truncated_input_rate', 0):.3f}")
    lines.append(f"- доля context_overflow: {s.get('context_overflow_rate', 0):.3f}")
    if s.get("department_mix"):
        lines.append(f"- микс отделов: {s['department_mix']}")
    il = s.get("input_length") or {}
    if il.get("mean") is not None:
        lines.append(
            f"- длина входа (символы): min {il['min']}, mean {il['mean']}, "
            f"p50 {il['p50']}, p95 {il['p95']}, max {il['max']}"
        )
    lines.append("")
    return "\n".join(lines) + "\n"


def load_config(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--window", type=int, default=None,
        help="rolling window (default: config window, 50)",
    )
    ap.add_argument(
        "--requests", default=None,
        help="path to requests.jsonl (default logs/requests.jsonl)",
    )
    ap.add_argument("--out", default=None, help="output dir (default artifacts/monitoring)")
    ap.add_argument("--release", default=None, help="release_id label for the report")
    args = ap.parse_args()

    cfg = load_config(REPO / "configs" / "monitoring.yaml")
    window = args.window or cfg.get("window", 50)

    requests_path = Path(args.requests) if args.requests else REPO / "logs" / "requests.jsonl"
    records = select_records(load_requests(requests_path), window)
    reference = load_reference(REPO)
    signals = compute_signals(records, reference, cfg["signals"])
    summary = summarize(records)

    release_id = args.release
    if not release_id:
        current = REPO / "releases" / "current.json"
        if current.is_file():
            release_id = json.loads(current.read_text(encoding="utf-8")).get("release_id")

    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "window": window,
        "release_id": release_id,
        "overall": overall_status(signals),
        "summary": summary,
        "signals": signals,
    }

    out_dir = Path(args.out) if args.out else REPO / "artifacts" / "monitoring"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path = out_dir / f"summary_{ts}.json"
    md_path = out_dir / f"summary_{ts}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_md(report), encoding="utf-8")
    print(f"wrote {json_path}")
    print(f"wrote {md_path}")
    print(f"overall: {report['overall']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
