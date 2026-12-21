"""Parse an upload in a child process with a memory cap, a CPU cap and a wall-clock timeout (Phase 4, C12).

A malicious file (decompression bomb, pathological PDF, huge spreadsheet) then kills a short-lived child
instead of the MCP server. On in compose (PARSE_SANDBOX=true); POSIX only, because it relies on
resource.setrlimit. Elsewhere, or when off, parse_file runs in-process as before (tests, Windows dev runs).

    python -m document_processing.sandbox <path> <max_pages>     (the child: prints the result as JSON)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from document_processing.parsers import ParseError, ParseResult, parse_file


def available() -> bool:
    return os.name == "posix"


def _limits(memory_mb: int, cpu_s: int):
    def apply() -> None:
        import resource

        limit = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
    return apply


def parse_isolated(path: Path, max_pages: int, *, timeout_s: float, memory_mb: int) -> ParseResult:
    """parse_file in a child process. Raises ParseError when the child fails, is killed or times out."""
    cmd = [sys.executable, "-m", "document_processing.sandbox", str(path), str(max_pages)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s,
                              preexec_fn=_limits(memory_mb, int(timeout_s) + 1),
                              cwd=str(Path(__file__).resolve().parent.parent))
    except subprocess.TimeoutExpired as e:
        raise ParseError(f"parsing took longer than {timeout_s:.0f} s and was stopped") from e
    if proc.returncode != 0:
        last = (proc.stderr.strip().splitlines() or ["killed"])[-1]
        if "MemoryError" in proc.stderr or proc.returncode < 0:
            raise ParseError(f"parsing exceeded the sandbox limits ({memory_mb} MB, {timeout_s:.0f} s)")
        raise ParseError(last[:200])
    out = json.loads(proc.stdout)
    if "error" in out:
        raise ParseError(out["error"])
    return ParseResult(pages=[(int(p), t) for p, t in out["pages"]], ocr_pages=out.get("ocr_pages", []))


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    try:
        r = parse_file(Path(args[0]), int(args[1]))
        print(json.dumps({"pages": r.pages, "ocr_pages": r.ocr_pages}))
    except ParseError as e:
        print(json.dumps({"error": str(e)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
