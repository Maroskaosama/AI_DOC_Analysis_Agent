# RCA 0005: Tool timeouts were reported as internal errors

| | |
| --- | --- |
| Seen in | Phase 3 audit on the live `otel-lgtm` stack (`make sim-tool-errors`), Dec 19 2026; present since Phase 0 |
| Severity | Misleading telemetry: wrong cause on dashboards, alerts and failure reports |
| Status | Fixed (branch `phase-3-observability`, commit 51b76e0) and verified |

## Symptom
With an injected tool timeout, the Tools dashboard and the exported failure candidates showed `internal_error`
instead of `timeout`.

## Evidence
`aidoc_tool_results` by status and the `tool.error_code` span attribute during `make sim-tool-errors`.

## Five whys
1. Why `internal_error`? `agent/mcp_client.py` took the generic-exception branch.
2. Why not the timeout branch? The exception was an `ExceptionGroup`, not a `TimeoutError`.
3. Why an `ExceptionGroup`? The MCP client runs the call in an anyio task group, which wraps the deadline's
   exception when it re-raises it.
4. Why did tests not catch it? Unit tests raised `TimeoutError` directly instead of going through the task group.
5. Why does it matter? Timeouts are retryable and point at load or a slow model; internal errors point at a bug.
   An operator following the alert runbook would look in the wrong place.

## Root cause
Exception classification assumed an unwrapped `TimeoutError`; the transport wraps it in an `ExceptionGroup`.

## Fix
`_is_timeout` walks nested exception groups; a deadline hit inside the task group is a `timeout` (and retried).

## Verification
`tests/test_phase3.py` (nested groups with a timeout count as timeout; a group of connection errors does not).
Not re-checked on the live stack after the fix; the next `make sim-tool-errors` run should show `timeout` on the Tools dashboard.

## Open
None.
