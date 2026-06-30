# Review Policy

Codex must review Kimi output before accepting it.

## Required Checks

- Inspect changed files.
- Inspect git diff.
- Inspect the attempt patch before applying it to the source repository.
- Confirm the diff matches the TASK_CARD.
- Confirm changed files stay in scope.
- Confirm required tests or checks ran.
- Confirm the implementation did not hide failures or weaken tests.
- Confirm no secrets, local machine paths, or temporary logs were committed.
- Confirm audit logs exist for the attempt.
- Confirm any `human_confirmation_required` result has been resolved by the user.

## Reject Conditions

- Kimi changed scope-excluded files.
- Kimi introduced unrelated rewrites.
- Kimi changed tests to match broken behavior.
- Kimi returned success with no meaningful diff.
- Kimi skipped required commands without a valid reason.
- Kimi left unresolved syntax, type, lint, or runtime errors.
- Kimi produced `command_denied`, `invalid_report`, or `scope_violation`.
- Kimi changed dependency or sensitive files without human confirmation.
