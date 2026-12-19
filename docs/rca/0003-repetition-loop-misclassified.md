# RCA 0003: A repetition loop aborted extraction and was counted as an infrastructure failure (DOC_016)

| | |
| --- | --- |
| Seen in | qwen2.5:1.5b development smoke test, PR #19 code, Dec 19 2026 |
| Severity | Failed task, and misleading failure statistics |
| Status | Fixed (PR #20) and verified |

## Symptom
Extraction on DOC_016 failed with Ollama's "prediction aborted, token repeat limit reached". The eval reported it
as an `infra_failure`, the same bucket as a dead server.

## Evidence
The smoke test's DOC_016 row (outcome `infra_failure`, error text above).

## Five whys
1. Why did extraction fail? Ollama stopped the generation because the model kept repeating tokens.
2. Why was it called infrastructure? The error classifier in `agent/llm.py` mapped every provider abort to a
   server-side kind; there was no kind for "the model looped".
3. Why does that matter? Infrastructure failures trigger recovery waits and, three in a row, stop the run; and in
   the report they point at the machine instead of the model. It would also have polluted RCA 0001's diagnosis.
4. Why did nothing recover? No retry used different sampling, and `extract_fields` had no fallback for a model
   that cannot produce output.
5. Why was the case not anticipated? The failure taxonomy was designed from server outages (RCA 0001), before a
   small model was run.

## Root cause
A model failure (repetition loop) was classified as infrastructure, and the tool had no recovery path for it.

## Fix (PR #20, code only)
- New error kind `repetition`, never infrastructure; also detected when an answer hits `max_tokens` while repeating.
- One corrective retry with `repeat_penalty` (`LLM_RETRY_REPEAT_PENALTY=1.3`).
- If it still loops, `extract_fields` reads the labelled text deterministically (`source: "rules"`,
  `model_error` kept and shown). Infrastructure failures are never replaced by this fallback.
- Reports: `model_error` / `model_errors_by_kind`, apart from `infra_failure`.

## Verification
`tests/test_smoke_regressions.py`: repetition is its own kind, one retry with a penalty, max-tokens loop caught,
fallback to labelled text, infrastructure failures not hidden, model errors in a node not counted as
infrastructure. Llama 3.2 3B smoke test: DOC_016 passed.

## Open
None.
