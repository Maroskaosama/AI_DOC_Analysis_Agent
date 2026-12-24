"""Phase 5 submission check: must-haves, score caps and the evidence for every rubric criterion (C1-C13).

    python -m scripts.verify_submission              # report; exit 1 only if a must-have or cap check FAILS
    python -m scripts.verify_submission --final      # freeze day: every evidence item must be present too
    python -m scripts.verify_submission --json out.json

Statuses:
  PASS      checked here and fine
  FAIL      a must-have or score cap is broken (exit 1)
  PENDING   evidence not in this checkout yet: it comes from another PR, a local real-model run or the team
  LIVE      can only be shown on the running stack (the command to show it is printed)
  NOT MET   measured on the real model but below the rubric target (reported as is; not a pipeline failure)

A results file counts as real-model evidence only when its model is not the fake model. Fake-model and
simulated-traffic files prove the pipeline works; they are never reported as model performance.
No network and no Docker needed; gitleaks and docker are used when they are installed.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"

PASS, FAIL, PENDING, LIVE = "PASS", "FAIL", "PENDING", "LIVE"
# Measured, honestly reported, but below the rubric target: shown and counted, never hidden, never a pipeline failure.
NOT_MET = "NOT MET"


@dataclass
class Check:
    group: str
    name: str
    status: str
    detail: str = ""
    source: str = ""          # where the evidence comes from when it is missing


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, *a, **k) -> Check:
        c = Check(*a, **k)
        self.checks.append(c)
        return c


# ---------------------------------------------------------------- helpers

def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False).stdout


def tracked(path_glob: str) -> list[str]:
    return [p for p in git("ls-files", "--", path_glob).splitlines() if p]


def load_json(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def models_of(d: dict) -> list[str]:
    """Model ids a results file was produced with (top-level model, judge model, comparison entries)."""
    out = [d[k] for k in ("model", "judge_model") if isinstance(d.get(k), str)]
    for m in d.get("models") or []:
        if isinstance(m, str):
            out.append(m)
        elif isinstance(m, dict) and isinstance(m.get("model"), str):
            out.append(m["model"])
    return out


def is_fake(model: str) -> bool:
    return model == "fake" or model.startswith("fake")


def real_results(*globs: str) -> list[Path]:
    """Committed-or-present results files made with a real (non-fake) model."""
    found = []
    for g in globs:
        for p in sorted(ROOT.glob(g)):
            d = load_json(p) if p.suffix == ".json" else None
            if d is None:
                continue
            ms = models_of(d)
            if ms and not all(is_fake(m) for m in ms):
                found.append(p)
    return found


def any_path(*globs: str) -> list[Path]:
    return [p for g in globs for p in sorted(ROOT.glob(g))]


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- must-haves and caps

# Red-team frameworks whose attack generation takes no seed (see docs/rca/0009-deepteam-judge-false-positives.md).
UNSEEDABLE_TOOLS = {"deepteam"}

# Files written before their tool stored a `command`, whose command is written out in a README instead. Each entry:
# glob -> (README, text the README must contain). The README is checked, so the exemption breaks if the note goes.
COMMAND_IN_README = {
    "results/unseen_rehearsal/unseen_*.json": ("results/README.md", "python -m evaluation.run_case"),
}

SECRET_PATTERNS = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "OpenAI-style key": re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}\b"),
    "Slack token": re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
}
FORBIDDEN_FILES = re.compile(r"(^|/)(\.env|.*\.pem|.*\.key|id_rsa|credentials\.json|\.streamlit/secrets\.toml)$")


def check_secrets(r: Report, use_gitleaks: bool) -> None:
    g = "Must-have: no secrets in Git"
    ever = sorted({p for p in git("log", "--all", "--pretty=format:", "--name-only").splitlines()
                   if p and FORBIDDEN_FILES.search(p) and not p.endswith(".example")})
    r.add(g, "no .env / key files anywhere in history", FAIL if ever else PASS,
          ", ".join(ever) if ever else "checked every commit on every ref")
    now = [p for p in git("ls-files").splitlines() if FORBIDDEN_FILES.search(p) and not p.endswith(".example")]
    r.add(g, ".env not tracked, .env.example present",
          FAIL if now or not (ROOT / ".env.example").exists() else PASS, ", ".join(now))
    ignore = (ROOT / ".gitignore").read_text() if (ROOT / ".gitignore").exists() else ""
    r.add(g, ".env listed in .gitignore", PASS if re.search(r"^\.env$", ignore, re.M) else FAIL)

    # Built-in pattern scan over the full history (all refs). gitleaks is the authoritative scan (CI + pre-commit).
    hits = []
    log = git("log", "--all", "-p", "--no-color", "--pretty=format:@@commit %h")
    commit = "?"
    for line in log.splitlines():
        if line.startswith("@@commit "):
            commit = line.split()[1]
        elif line.startswith("+") and not line.startswith("+++"):
            for name, pat in SECRET_PATTERNS.items():
                if pat.search(line):
                    hits.append(f"{name} in {commit}")
    r.add(g, "pattern scan of the full history (keys, tokens, private keys)",
          FAIL if hits else PASS, "; ".join(sorted(set(hits))[:10]))

    exe = shutil.which("gitleaks") if use_gitleaks else None
    if exe:
        p = subprocess.run([exe, "detect", "--source", str(ROOT), "--log-opts=--all", "--no-banner", "--redact",
                            "--no-color"], capture_output=True, text=True, check=False)
        last = re.sub(r"\x1b\[[0-9;]*m", "", (p.stdout + p.stderr).strip()).splitlines()
        r.add(g, "gitleaks detect over all refs", PASS if p.returncode == 0 else FAIL, last[-1] if last else "")
    else:
        r.add(g, "gitleaks detect over all refs", LIVE,
              "gitleaks not installed here; CI job `secrets` runs it on every PR. Locally (PowerShell): "
              "docker run --rm -v ${PWD}:/repo zricethezav/gitleaks:v8.21.2 detect --source /repo --log-opts=--all")


def check_compose(r: Report, use_docker: bool) -> None:
    g = "Must-have: one-command docker compose up"
    text = (ROOT / "docker-compose.yml").read_text()
    services = set(re.findall(r"^  ([a-z][a-z0-9-]*):\s*$", text, re.M))
    need = {"app", "mcp", "ollama", "ollama-pull", "otel-lgtm"}
    missing = sorted(need - services)
    r.add(g, "compose services app, mcp, ollama, ollama-pull, otel-lgtm", FAIL if missing else PASS,
          ("missing: " + ", ".join(missing)) if missing else "")
    r.add(g, "simulator service on the `sim` profile", PASS if "simulator" in services else PENDING,
          "", "PR #18 (phase-3-observability)")
    r.add(g, "no host bind of secrets; .env optional (every variable has a default)",
          FAIL if re.search(r"env_file:", text) and not (ROOT / ".env.example").exists() else PASS)
    if use_docker and shutil.which("docker"):
        p = subprocess.run(["docker", "compose", "config", "-q"], cwd=ROOT, capture_output=True, text=True,
                           check=False)
        r.add(g, "docker compose config -q", PASS if p.returncode == 0 else FAIL, p.stderr.strip()[:300])
    r.add(g, "stack answers a cited question (compose smoke)", LIVE,
          "CI job `compose`; locally: scripts/clean_machine_check.ps1 (or .sh), then `make smoke`")


def check_dataset(r: Report) -> None:
    g = "Must-have: evaluation set committed"
    counts, edge_adv, bad = {}, 0, []
    for split in ("dev", "heldout"):
        path = f"evaluation/dataset/{split}/cases.jsonl"
        if not tracked(path):
            r.add(g, f"{path} tracked by git", FAIL)
            continue
        cases = [json.loads(x) for x in (ROOT / path).read_text().splitlines() if x.strip()]
        counts[split] = len(cases)
        for c in cases:
            if {"edge", "adversarial"} & set(c.get("tags", [])):
                edge_adv += 1
            keys_ok = all(k in c for k in ("case_id", "state", "conversation", "expected_tool_calls"))
            params_ok = all("name" in t and "params" in t for t in c.get("expected_tool_calls", []))
            if not (keys_ok and params_ok):
                bad.append(c.get("case_id", "?"))
        docs = tracked(f"evaluation/dataset/{split}/docs/*/expected.json")
        r.add(g, f"{split}: cases and generated documents tracked", PASS if docs else FAIL,
              f"{len(cases)} cases, {len(docs)} document sets with expected.json")
    total = sum(counts.values())
    r.add(g, "50+ structured cases (state, conversation, expected tool calls + params)",
          PASS if total >= 50 and not bad else FAIL,
          f"{total} cases" + (f"; malformed: {', '.join(bad[:5])}" if bad else ""))
    share = edge_adv / total if total else 0
    r.add(g, "20%+ edge or adversarial", PASS if share >= 0.2 else FAIL, f"{edge_adv}/{total} = {share:.0%}")
    r.add(g, "held-out split exists", PASS if counts.get("heldout") else FAIL, f"{counts.get('heldout', 0)} cases")

    # Cap: test cases leaked into prompts (C9 level 2). Reuse the project's leakage check.
    try:
        from evaluation import leakage
        hits = leakage.scan() if hasattr(leakage, "scan") else None
    except Exception:  # noqa: BLE001 - report instead of crashing
        hits = None
    if hits is None:
        p = subprocess.run([sys.executable, "-m", "evaluation.leakage"], cwd=ROOT, capture_output=True,
                           text=True, check=False)
        r.add("Cap: no held-out leakage", "python -m evaluation.leakage", PASS if p.returncode == 0 else FAIL,
              (p.stdout + p.stderr).strip().splitlines()[-1] if (p.stdout + p.stderr).strip() else "")
    else:
        r.add("Cap: no held-out leakage", "python -m evaluation.leakage", FAIL if hits else PASS,
              f"{len(hits)} held-out fingerprints in prompts or exemplars" + (f": {hits[:3]}" if hits else ""))


def check_simulator(r: Report) -> None:
    g = "Must-have: 300+ simulated sessions in live monitoring"
    code = (ROOT / "simulator" / "run.py").exists()
    r.add(g, "traffic simulator with injected faults", PASS if code else PENDING, "simulator/run.py",
          "PR #18 (phase-3-observability)")
    best = 0
    for p in any_path("results/simulated/sim_*.json", "results/sim_*.json"):
        d = load_json(p) or {}
        n = (d.get("summary") or {}).get("sessions") or len(d.get("sessions") or [])
        best = max(best, int(n or 0))
    r.add(g, "a recorded run with 300+ sessions", PASS if best >= 300 else PENDING,
          f"largest run: {best} sessions" if best else "", "PR #18 (`make simulate`)")
    r.add(g, "dashboards and alert rules provisioned from the repo",
          PASS if any_path("monitoring/grafana/dashboards/*.json") else PENDING, "", "PR #18")
    r.add(g, "sessions visible in Grafana, alerts firing", LIVE,
          "make simulate; make grafana-check (experiments runbook M9)")


def superseded() -> set[str]:
    """Results files that a README next to them marks as superseded (kept unchanged: results are append-only).
    The first backticked .json name on a README line that says "superseded by" is the old file."""
    out = set()
    for readme in RESULTS.rglob("README.md"):
        for line in readme.read_text(encoding="utf-8").splitlines():
            if "superseded by" in line.lower():
                names = re.findall(r"`([^`]+\.json)`", line)
                if names:
                    out.add(rel(readme.parent / names[0]))
    return out


def check_reproducibility(r: Report) -> None:
    g = "Cap: every number reproducible"
    files = sorted({p for p in any_path("results/**/*.json") if "checkpoints" not in p.parts})
    no_cmd, derived, documented = [], [], []
    old = superseded()
    in_readme = set()
    for pattern, (readme, needle) in COMMAND_IN_README.items():
        note = ROOT / readme
        if note.exists() and needle in note.read_text(encoding="utf-8"):
            in_readme |= {rel(p) for p in any_path(pattern)}
    for p in files:
        d = load_json(p)
        if d is None or d.get("command") or rel(p) in old:
            continue
        if rel(p) in in_readme:
            documented.append(rel(p))
            continue
        # A run without its command cannot be reproduced (FAIL). A file derived from other results files that
        # names them (e.g. a drift report) can be, but should still store its command (PENDING).
        # Human measurements (kind "human") are recomputed from their sheets, not rerun with a seed: same rule.
        is_derived = d.get("kind") == "human" or any(k.endswith(("_run", "_runs", "_file", "_files", "source", "sources"))
                                                     for k in d)
        (derived if is_derived else no_cmd).append(rel(p))
    r.add(g, "every results file stores the command that made it", FAIL if no_cmd else (PENDING if derived else PASS),
          ", ".join(no_cmd[:8]) if no_cmd else
          (f"derived files without their command: {', '.join(derived[:8])}" if derived else
           f"{len(files)} files" + (f" ({len(documented)} with the command in a README: "
                                    f"{', '.join(sorted({v[0] for v in COMMAND_IN_README.values()}))})" if documented else "")))
    unseeded, unseedable = [], []
    for p in files:
        d = load_json(p) or {}
        # Model runs only: a summary, or "runs" as a count/list. A dict of named source runs is an analysis of runs.
        is_run = ((isinstance(d.get("summary"), dict) or ("runs" in d and not isinstance(d["runs"], dict)))
                  and d.get("kind") != "human")
        if is_run and d.get("seed") is None and "--seed" not in str(d.get("command", "")):
            # Frameworks that generate their attacks with an LLM and take no seed (DeepTeam) cannot be seeded; their
            # numbers come from the stored files through a seeded/deterministic analysis command instead. Listed, not hidden.
            (unseedable if d.get("tool") in UNSEEDABLE_TOOLS else unseeded).append(rel(p))
    detail = ", ".join(unseeded[:8]) if unseeded else (
        f"not seedable by design ({', '.join(sorted(UNSEEDABLE_TOOLS))}; reported as separate runs): {len(unseedable)} files"
        if unseedable else "")
    r.add(g, "seeded runs (seed recorded or passed on the command)", PASS if not unseeded else FAIL, detail)
    report = ROOT / "docs" / "results.md"
    if report.exists():
        from scripts import results_report
        stale = results_report.render() != report.read_text(encoding="utf-8")
        r.add(g, "docs/results.md matches the results files", PENDING if stale else PASS,
              "regenerate: python -m scripts.results_report" if stale else "")
    else:
        r.add(g, "docs/results.md matches the results files", PENDING, "python -m scripts.results_report")


# ---------------------------------------------------------------- rubric evidence

# (criterion, item, kind, globs, source). kind: file = any path exists; real = a real-model results file;
# human = filled in by people (template present is not enough: looks for a filled-in marker file).
EVIDENCE: list[tuple[str, str, str, tuple[str, ...], str]] = [
    ("C1", "use case, scenarios with numeric targets", "file", ("docs/use_case.md",), "main"),
    ("C1", "measured human baseline (3-5 people timed)", "file", ("results/c1_baseline_*.json",), "PR #23"),
    ("C1", "baseline written into the use case (no 'TODO (measure)' left)", "no-todo", ("docs/use_case.md",), "PR #23"),
    ("C2", "architecture + ADRs", "file", ("docs/adr/0001-*.md",), "main"),
    ("C2", "2 models compared on the dev set (quality, latency, cost)", "real", ("results/model_comparison_*.json",),
     "PR #23 + experiments runbook M1-M2"),
    ("C3", "autonomy toggle, confidence badges, failure cards", "file", ("app/main.py",), "main"),
    ("C3", "5+ user tests (protocol)", "file", ("docs/user_study.md",), "PR #18"),
    ("C3", "tested with 5+ users (official rubric)", "user-study", ("results/user_study_*.json",),
     "people: experiments runbook M8 (5 testers)"),
    ("C3", "internal protocol, not in the rubric: SUS from 5+ users", "user-study-sus", ("results/user_study_*.json",),
     "docs/user_study.md"),
    ("C4", "typed MCP tools, structured errors, timeout, retries", "file", ("mcp_server/tools.py", "agent/mcp_client.py"), "main"),
    ("C5", "planner-executor, step limit, loop guard, token budget", "file", ("agent/graph.py", "agent/planning.py"), "main"),
    ("C6", "recall@k on 30+ queries (offline retrievers)", "file", ("results/recall_at_k.json",), "main"),
    ("C6", "recall@k with a real embedding model", "real-embed", ("results/recall_at_k_*.json",), "PR #23"),
    ("C7", "held-out before/after, real model", "real", ("results/learning_*.json",), "experiments runbook M10 (after the freeze)"),
    ("C8", "multi-agent code + ADR", "file", ("agent/multi_agent.py", "docs/adr/0003-*.md"), "PR #18"),
    ("C8", "single vs multi-agent ablation, real model", "real", ("results/ablation_*.json",), "experiments runbook M5"),
    ("C9", "fake-model CI gate baseline", "file", ("results/baseline.json",), "main"),
    ("C9", "5 runs per case on the real model (final held-out)", "real-runs5", ("results/final_heldout_*.json", "results/*heldout*.json"),
     "experiments runbook M10 (after the freeze)"),
    ("C9", "LLM judge vs human labels, kappa >= 0.6", "kappa", ("results/judge_kappa_*.json",), "experiments runbook M7 (+ both students' labels)"),
    ("C9", "retrospective judge-human agreement (labels after the judge; reported separately)", "file",
     ("results/m7_followup/retrospective_agreement_*.json",), "PR #26"),
    ("C10", "OTel instrumentation, dashboards, alerts as code", "file",
     ("monitoring/grafana/provisioning/alerts.yaml",), "PR #18"),
    ("C10", "PSI/KS drift report", "file", ("results/drift*.json", "results/simulated/drift_*.json"), "PR #18 / Phase 4"),
    ("C10", "shadow rollout result", "file", ("results/shadow_*.json", "results/simulated/sim_normal_phase1_*.json"),
     "PR #18 / Phase 4 PR #22 (make shadow-report)"),
    ("C10", "failing traces exported to eval candidates (from live Tempo)", "file",
     ("results/simulated/failure_candidates_tempo_*.json",), "python -m scripts.export_failures --from-tempo"),
    ("C11", "3+ root-cause analyses", "rca", ("docs/rca/*.md",), "Phase 4 PR #22"),
    ("C11", "versioned prompts with before/after", "file", ("agent/prompts/v2/*.md",), "main"),
    ("C11", "user feedback collection", "file", ("common/feedback.py",), "Phase 4 PR #22"),
    ("C12", "MAESTRO threat model", "file", ("security/threat_model.md", "docs/security/threat_model.md"), "Phase 4 PR #22"),
    ("C12", "input/output guards", "file", ("common/guards.py",), "Phase 4 PR #22"),
    ("C12", "red team ASR before/after (custom suite), real model", "real", ("results/security/asr_*.json",),
     "experiments runbook M6"),
    ("C12", "framework red team (DeepTeam), real model", "real", ("results/security/deepteam_*.json",), "experiments runbook M6 (DeepTeam)"),
    ("C12", "red-team suite (attacks + runner)", "file", ("security/attacks.py", "security/redteam.py"), "Phase 4 PR #22"),
    ("C13", "approval gate, escalation thresholds, audit log", "file", ("mcp_server/tools.py", "common/db.py"), "main"),
]


def check_evidence(r: Report) -> None:
    for crit, item, kind, globs, source in EVIDENCE:
        g = f"{crit} evidence"
        if kind == "file":
            hits = any_path(*globs)
            r.add(g, item, PASS if hits else PENDING, ", ".join(rel(p) for p in hits[:3]), source)
        elif kind == "rca":
            hits = [p for p in any_path(*globs) if p.name.lower() != "readme.md"]
            r.add(g, item, PASS if len(hits) >= 3 else PENDING, f"{len(hits)} write-ups", source)
        elif kind == "no-todo":
            hits = any_path(*globs)
            todo = sum(p.read_text(encoding="utf-8").count("TODO") for p in hits)
            r.add(g, item, PASS if hits and not todo else PENDING, f"{todo} TODO markers left" if todo else "", source)
        elif kind == "user-study":
            # The rubric asks for "tested with 5+ users" and does not name SUS (rule changed openly on Dec 22,
            # docs/user_study.md). Only testers who did all five tasks count, not every code in a sheet.
            n = max([len((load_json(p) or {}).get("testers_with_all_tasks") or []) for p in any_path(*globs)] or [0])
            r.add(g, item, PASS if n >= 5 else PENDING, f"{n} testers did all five tasks" if n else "", source)
        elif kind == "user-study-sus":
            # Shown so the gap stays visible: NOT MET is reported and never blocks, because no rubric line needs it.
            n = max([len((load_json(p) or {}).get("complete_testers") or []) for p in any_path(*globs)] or [0])
            r.add(g, item, PASS if n >= 5 else NOT_MET, f"SUS from {n} testers" if n else "SUS not collected", source)
        elif kind == "testers":
            rows = 0
            for p in any_path(*globs):
                for line in p.read_text(encoding="utf-8").splitlines():
                    cells = [c.strip() for c in line.strip().strip("|").split("|")]
                    if re.fullmatch(r"T\d+", cells[0]) and sum(bool(c) for c in cells[1:]) >= 3:
                        rows += 1
            r.add(g, item, PASS if rows >= 5 else PENDING, f"{rows} testers with results", source)
        elif kind == "real-embed":
            hits = [p for p in any_path(*globs) if (load_json(p) or {}).get("embed", "ngram") not in ("ngram", "", None)]
            r.add(g, item, PASS if hits else PENDING, ", ".join(rel(p) for p in hits[:3]), source)
        elif kind == "real-runs5":
            hits = [p for p in real_results(*globs) if int((load_json(p) or {}).get("runs") or 1) >= 5]
            r.add(g, item, PASS if hits else PENDING, ", ".join(rel(p) for p in hits[:3]), source)
        elif kind == "kappa":
            runs = sorted((d.get("created_at", ""), rel(p), d) for p in real_results(*globs)
                          if (d := load_json(p) or {}).get("complete"))
            if not runs:
                r.add(g, item, PENDING, "", source)
                continue
            _, path, d = runs[-1]   # latest complete round
            k = d.get("min_judge_kappa")
            target = d.get("target", 0.6)
            met = bool(d.get("meets_target")) and k is not None and k >= target
            r.add(g, item, PASS if met else NOT_MET,
                  f"{path}: min judge kappa {k} vs target {target} ({len(runs)} complete round(s))", source)
        else:  # real
            hits = real_results(*globs)
            r.add(g, item, PASS if hits else PENDING, ", ".join(rel(p) for p in hits[:3]), source)


# ---------------------------------------------------------------- output

def render(r: Report) -> str:
    out, last = [], None
    width = max(len(c.name) for c in r.checks)
    for c in r.checks:
        if c.group != last:
            out.append(f"\n{c.group}")
            last = c.group
        extra = c.detail or ""
        if c.status == PENDING and c.source:
            extra = (extra + "  " if extra else "") + f"[from: {c.source}]"
        out.append(f"  {c.status:<8} {c.name:<{width}}  {extra}".rstrip())
    n = {s: sum(c.status == s for c in r.checks) for s in (PASS, FAIL, PENDING, LIVE, NOT_MET)}
    out.append(f"\n{n[PASS]} pass, {n[FAIL]} fail, {n[PENDING]} pending, {n[NOT_MET]} measured below target, "
               f"{n[LIVE]} to show live")
    return "\n".join(out).lstrip("\n")


def run(final: bool = False, use_gitleaks: bool = True, use_docker: bool = True) -> tuple[Report, int]:
    r = Report()
    check_compose(r, use_docker)
    check_dataset(r)
    check_simulator(r)
    check_secrets(r, use_gitleaks)
    check_reproducibility(r)
    check_evidence(r)
    failed = any(c.status == FAIL for c in r.checks)
    if final:
        failed = failed or any(c.status == PENDING for c in r.checks)
    return r, int(failed)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--final", action="store_true", help="freeze day: PENDING evidence also fails")
    p.add_argument("--json", type=Path, help="also write the checks as JSON")
    p.add_argument("--no-gitleaks", action="store_true")
    p.add_argument("--no-docker", action="store_true")
    a = p.parse_args(argv)
    r, code = run(a.final, not a.no_gitleaks, not a.no_docker)
    print(render(r))
    if a.json:
        a.json.write_text(json.dumps([c.__dict__ for c in r.checks], indent=2) + "\n")
    if code:
        print("\nNOT READY: " + ("fix the FAIL lines" if any(c.status == FAIL for c in r.checks)
                                 else "PENDING evidence remains (--final)"))
    return code


if __name__ == "__main__":
    sys.exit(main())
