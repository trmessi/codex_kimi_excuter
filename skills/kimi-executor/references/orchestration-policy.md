# Orchestration Policy

Codex is the orchestrator. This plugin does not provide or require a standalone CLI, background orchestrator, or external control loop.

## Fixed Codex Flow

1. Read repository context and decide whether Kimi delegation is appropriate.
2. Call `create_context_pack` for the source repository.
3. Build a structured TASK_CARD using the returned `context_pack_id`.
4. Call `run_kimi_task`.
5. Inspect the returned `status`, `failure_type`, patch path, changed files, and raw log path.
6. If needed, call `inspect_attempt`.
7. Run required checks through `run_project_tests` when verification is not already sufficient.
8. Review the patch manually as Codex supervisor.
9. If accepted, call `apply_attempt_patch`.
10. If rejected, call `discard_attempt`.
11. If fallback is required, Codex implements directly in the source repository and runs verification.

## Failure Decision Table

| failure_type | Codex action |
| --- | --- |
| `success` | Review patch, run checks if needed, then apply or discard. |
| `human_confirmation_required` | Ask the user before continuing. Do not auto-apply. |
| `timeout` | Retry once if policy allows, otherwise discard and fallback to Codex. |
| `test_failed` | Inspect logs; retry once if the fix is still scoped, otherwise fallback. |
| `cli_error` | Do not retry blindly. Fix configuration or fallback to Codex. |
| `scope_violation` | Discard attempt and fallback to Codex. |
| `command_denied` | Do not bypass policy. Ask user only if the command is genuinely required. |
| `no_diff` | Retry once only if the TASK_CARD was ambiguous, otherwise fallback. |
| `invalid_task_card` | Regenerate TASK_CARD; do not call Kimi again with the same payload. |
| `invalid_report` | Treat as unreliable; discard and fallback unless retry is explicitly justified. |
| `acceptance_failed` | Review issues; retry once or fallback. |
| `internal_error` | Inspect logs, avoid applying patches, and fallback if unresolved. |

## Apply Rules

- Apply only reviewed patches.
- Never apply when `confirmation_request` is present and unresolved.
- Never apply after `scope_violation`, `command_denied`, `invalid_task_card`, or `invalid_report`.
- Prefer `discard_attempt` before retry or fallback.

## Prompt Cache Guidance

- `context_pack_id`, `cache_key`, `repo_head`, `file_hashes`, `diff_summary`, temporary paths, and log paths are audit metadata for Codex and MCP.
- Do not include those dynamic fields in Kimi-facing task instructions.
- Kimi should receive only the stable executor rules and the minimum task payload needed to implement the scoped change.

## Fallback Rules

Fallback is a Codex behavior, not an MCP tool. When fallback triggers, Codex directly edits the source repository, runs verification, and explains that Kimi was not accepted.

## No Standalone Entry

Do not create or depend on commands such as:

```text
python -m codex_kimi_executor run ...
```

The user works through Codex. Codex calls MCP tools according to this policy.
