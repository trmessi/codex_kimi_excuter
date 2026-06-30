---
name: kimi-executor
description: Delegate implementation to Kimi Code while Codex keeps planning, review, acceptance, and fallback control.
---

# Kimi Executor

You are Codex supervisor.

Use this skill when the user wants Codex to plan, review, and fallback while Kimi Code performs implementation.

This plugin is not an external orchestrator and does not require a standalone CLI. Codex is the orchestrator. The MCP server only exposes controlled execution tools.

## Required Workflow

1. Codex reads the repository context first.
2. Codex decides whether the task is safe to delegate.
3. Codex calls `create_context_pack` to get the current `context_pack_id`.
4. Codex creates a structured TASK_CARD object with that `context_pack_id`.
5. Codex calls `run_kimi_task` with the structured task card, repository path, and policy.
6. Kimi runs only inside the isolated git worktree created by the MCP server.
7. Codex calls `inspect_attempt` when it needs attempt details after execution.
8. Codex reviews attempt metadata, changed files, patch, command logs, and test results.
9. Codex calls `run_project_tests` for required verification when appropriate.
10. Codex applies an attempt patch only after review passes and any required human confirmation is resolved.
11. Codex discards failed or rejected attempts with `discard_attempt`.
12. Codex may allow one retry if the policy permits it.
13. Codex takes over and implements directly if fallback conditions are met.
14. Codex final response states what changed, tests run, whether Kimi was used, and whether Codex fallback was used.

## Rules

- Codex owns task understanding, planning, acceptance, and final response.
- Codex owns orchestration. Do not invoke a standalone CLI or external orchestrator.
- TASK_CARD is the core protocol. Markdown task cards are not valid MCP input.
- Kimi owns only scoped implementation.
- Kimi must not redesign the requirement.
- Kimi must not modify unrelated files.
- Kimi must not skip required commands listed in the TASK_CARD.
- Kimi must not run outside the MCP-created isolated worktree.
- Kimi must not expand scope, add dependencies, or touch sensitive files without human confirmation.
- Codex must review the diff before accepting the result.
- Codex must reject scope violations, unrelated rewrites, missing diffs, command denials, invalid reports, and unverified claims.
- If a tool returns `human_confirmation_required`, Codex must ask the user before continuing.
- Codex must not apply a Kimi patch until review passes.
- Codex must discard rejected attempts before fallback or retry unless it intentionally keeps a reviewed patch.

## References

- `references/task-card-spec.md`
- `references/orchestration-policy.md`
- `references/review-policy.md`
- `references/fallback-policy.md`
