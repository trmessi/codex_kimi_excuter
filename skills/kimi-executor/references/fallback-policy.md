# Fallback Policy

Codex must take over when delegation is no longer reliable. Fallback is implemented by Codex directly editing the source repository, not by an external CLI or standalone orchestrator.

## Fallback Triggers

1. Kimi execution fails.
2. Kimi times out.
3. Kimi fails tests twice.
4. Kimi modifies files outside the TASK_CARD scope.
5. Kimi introduces unrelated large refactors.
6. Kimi reports completion but produces no meaningful diff.
7. Kimi does not run specified tests.
8. Kimi's implementation conflicts with the TASK_CARD.
9. Kimi returns `command_denied`, `invalid_report`, or `invalid_task_card`.
10. Kimi requires human confirmation and the user declines.

## Fallback Handling

Codex should not blindly discard Kimi's result. Codex should inspect the diff and then:

- keep useful scoped changes,
- revert or repair risky changes,
- complete missing work directly,
- run verification again before final response.

Fallback should not use `reset_kimi_changes` against the source repository. Discard isolated attempts with `discard_attempt`.

## Failure Type Handling

- `timeout`: retry once if policy allows, otherwise discard and fallback.
- `test_failed`: inspect logs and retry once only if the next attempt remains scoped.
- `cli_error`: fix Kimi CLI configuration or fallback; do not retry blindly.
- `scope_violation`: discard and fallback.
- `command_denied`: do not bypass policy; ask the user only if the command is necessary.
- `no_diff`: retry only if the TASK_CARD was ambiguous; otherwise fallback.
- `invalid_task_card`: regenerate the TASK_CARD.
- `invalid_report`: discard and fallback unless a retry is explicitly justified.
- `acceptance_failed`: review issues, then retry or fallback.
- `human_confirmation_required`: ask the user before continuing.
