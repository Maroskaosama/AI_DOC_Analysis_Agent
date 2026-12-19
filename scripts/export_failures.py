"""Failing traces -> eval candidates (C10 "failing traces exported to evals").

    python -m scripts.export_failures --from-tempo --minutes 120          # Tempo via Grafana (live stack)
    python -m scripts.export_failures --from-sim results/simulated/sim_normal_phase1_fake_seed42.json

Finds failed work and writes one candidate case per distinct failure to evaluation/dataset/candidates/:

- Tempo: traces whose `agent.task` span has status ERROR (failed, guard-stopped or crashed tasks), plus tasks
  that escalated after a tool failure. Simulator traces carry `sim.case_id`, so the candidate gets the dev case's
  conversation and expected results; other traffic gets a skeleton (expected fields null, to fill in).
- Simulator results: sessions the online checker failed (wrong answer, wrong escalation, crash).

Candidates are **never scored and never used for tuning** until a person reviews them: `split` is "candidate",
`needs_review` is true, and evaluation/run_eval.py only reads dev/ and heldout/. To promote one, a person checks
the expected fields, then moves it into evaluation/dataset/dev/ (never held-out: held-out stays untouched).

Everything written is redacted with common.redaction (spans are already redacted at export; simulator files are
redacted here). Requests are never on spans, so a Tempo-only candidate from user traffic has no request text: the
reviewer writes it from the trace.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES = ROOT / "evaluation" / "dataset" / "candidates"
DEV_CASES = ROOT / "evaluation" / "dataset" / "dev" / "cases.jsonl"
HELDOUT_CASES = ROOT / "evaluation" / "dataset" / "heldout" / "cases.jsonl"
FAILING_TASKS = '{ name = "agent.task" && status = error }'
ESCALATED_AFTER_TOOL_ERROR = '{ name = "agent.task" && span.task.escalated = true } >> { name =~ "tool\\\\..*" && status = error }'


def _redact(v):
    from common.redaction import redact

    if isinstance(v, str):
        return redact(v)
    if isinstance(v, list):
        return [_redact(x) for x in v]
    if isinstance(v, dict):
        return {k: _redact(x) for k, x in v.items()}
    return v


def _cases(path: Path) -> dict[str, dict]:
    return {c["case_id"]: c for c in (json.loads(x) for x in path.read_text().splitlines() if x.strip())}


def candidate(*, source: str, observed: dict, base: dict | None, request: str | None = None) -> dict:
    """A candidate in the eval case format. With a dev case as base, expected fields come from it."""
    if base is not None and base.get("split") != "dev":
        raise ValueError("candidates are only derived from dev cases")
    conv = [{"role": "user", "content": request}] if request else (base or {}).get("conversation") or \
        [{"role": "user", "content": None}]
    key = json.dumps([(base or {}).get("case_id"), observed.get("fault"), observed.get("status"),
                      observed.get("failed_tools"), observed.get("workflow")], sort_keys=True)
    cid = "CAND_" + hashlib.sha256(key.encode()).hexdigest()[:10]
    return _redact({
        "case_id": cid, "split": "candidate", "needs_review": True, "source": source,
        "derived_from": (base or {}).get("case_id"),
        "scenario": (base or {}).get("scenario"),
        "tags": sorted(set((base or {}).get("tags", [])) | {"from_failure"} | ({f"fault:{observed['fault']}"} if observed.get("fault") else set())),
        "state": (base or {}).get("state") or {"user_id": None, "autonomy_mode": observed.get("autonomy_mode"), "documents": []},
        "conversation": conv,
        "expected_tool_calls": (base or {}).get("expected_tool_calls"),
        "expected_result": (base or {}).get("expected_result"),
        "expected_escalation": (base or {}).get("expected_escalation"),
        "observed": observed,
        "review_notes": ("Expected fields copied from the dev case; check they still hold under the observed fault."
                         if base else "Fill in the request, documents and expected fields from the trace."),
    })


# ---------------------------------------------------------------- simulator results

def from_sim(path: Path) -> list[dict]:
    run = json.loads(path.read_text())
    dev = _cases(DEV_CASES)
    out = []
    for s in run["sessions"]:
        if s.get("pass"):
            continue
        base = dev.get(s["case_id"])
        observed = {"run_id": run["run_id"], "model": run.get("model"), "trace_id": s.get("trace_id"),
                    "workflow": s.get("workflow"), "status": s.get("status"), "escalated": s.get("escalated"),
                    "fault": s.get("fault"), "errors": s.get("errors", []), "confidence": s.get("confidence"),
                    "failed_tools": None}
        out.append(candidate(source=f"simulator:{path.name}", observed=observed, base=base, request=s.get("request")))
    return out


# ---------------------------------------------------------------- Tempo

def _attrs(span: dict) -> dict:
    out = {}
    for a in span.get("attributes", []):
        v = a.get("value", {})
        out[a["key"]] = next(iter(v.values()), None) if v else None
    return out


def trace_summary(trace: dict) -> dict:
    """Flatten an OTLP-JSON trace from Tempo into what a candidate needs."""
    spans = [sp for b in trace.get("batches", trace.get("resourceSpans", []))
             for ss in b.get("scopeSpans", b.get("instrumentationLibrarySpans", [])) for sp in ss.get("spans", [])]
    task = next((sp for sp in spans if sp["name"] == "agent.task"), None)
    sim = next((sp for sp in spans if sp["name"] == "sim.session"), None)
    ta, sa = _attrs(task) if task else {}, _attrs(sim) if sim else {}
    errors = [f"{sp['name']}: {sp.get('status', {}).get('message', '')}".strip(": ")
              for sp in spans if sp.get("status", {}).get("code") in (2, "STATUS_CODE_ERROR")]
    failed_tools = sorted({sp["name"].split(".", 1)[1] for sp in spans
                           if sp["name"].startswith("tool.") and sp.get("status", {}).get("code") in (2, "STATUS_CODE_ERROR")})
    return {"workflow": ta.get("workflow"), "status": ta.get("task.status"), "escalated": ta.get("task.escalated"),
            "autonomy_mode": ta.get("autonomy_mode"), "source": ta.get("traffic.source"),
            "prompt_version": ta.get("prompt.version"), "session_id": ta.get("session.id"),
            "case_id": sa.get("sim.case_id"), "fault": sa.get("sim.fault") if sa.get("sim.fault") != "none" else None,
            "failed_tools": failed_tools, "errors": sorted(set(errors))[:10]}


def from_tempo(grafana, minutes: int, limit: int) -> list[dict]:
    end = int(time.time())
    ids: list[str] = []
    for q in (FAILING_TASKS, ESCALATED_AFTER_TOOL_ERROR):
        res = grafana.get("/api/datasources/proxy/uid/tempo/api/search", q=q, start=end - minutes * 60, end=end, limit=limit)
        ids += [t["traceID"] for t in res.get("traces", []) if t["traceID"] not in ids]
    dev = _cases(DEV_CASES)
    out = []
    for tid in ids[:limit]:
        summary = trace_summary(grafana.get(f"/api/datasources/proxy/uid/tempo/api/traces/{tid}"))
        if summary["source"] == "shadow":  # the shadow arm is scored by the simulator, not exported
            continue
        base = dev.get(summary["case_id"]) if summary.get("case_id") else None
        out.append(candidate(source="tempo", observed={**summary, "trace_id": tid}, base=base))
    return out


# ---------------------------------------------------------------- write

def write(cands: list[dict], out_dir: Path) -> list[Path]:
    """One file per distinct failure (same id = same case, fault, status, failed tools): re-running is idempotent."""
    held = {c["conversation"][-1]["content"] for c in _cases(HELDOUT_CASES).values()}
    out_dir.mkdir(parents=True, exist_ok=True)
    paths, seen = [], set()
    for c in cands:
        if c["case_id"] in seen:
            continue
        seen.add(c["case_id"])
        req = c["conversation"][-1]["content"]
        if req and req in held:  # cannot happen for dev-derived candidates; a hard stop if it ever does
            raise SystemExit(f"{c['case_id']}: request matches a held-out case; not exported")
        p = out_dir / f"{c['case_id']}.json"
        p.write_text(json.dumps(c, indent=2) + "\n")
        paths.append(p)
    return paths


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Export failing traces / sessions as eval candidates")
    p.add_argument("--from-sim", type=Path, nargs="*", default=[])
    p.add_argument("--from-tempo", action="store_true")
    p.add_argument("--minutes", type=int, default=120)
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--url", default="http://localhost:3000")
    p.add_argument("--user", default="admin")
    p.add_argument("--password", default="admin")
    p.add_argument("--out", type=Path, default=CANDIDATES)
    a = p.parse_args(argv)
    if not a.from_sim and not a.from_tempo:
        p.error("give --from-tempo and/or --from-sim FILE")
    cands = [c for f in a.from_sim for c in from_sim(f)]
    if a.from_tempo:
        from scripts.grafana_check import Grafana

        cands += from_tempo(Grafana(a.url, a.user, a.password), a.minutes, a.limit)
    paths = write(cands, a.out)
    by_status: dict[str, int] = {}
    for c in cands:
        by_status[str(c["observed"].get("status"))] = by_status.get(str(c["observed"].get("status")), 0) + 1
    print(f"{len(cands)} failures -> {len(paths)} distinct candidates in {a.out} (needs_review: true)")
    print("by status: " + ", ".join(f"{k} {v}" for k, v in sorted(by_status.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
