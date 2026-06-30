# Troubleshooting

## `unknown option '--print'`

Kimi Code CLI 0.19.x uses `--prompt` for non-interactive execution.

Fix:

- Use a plugin version whose `run_kimi_task` command invokes `kimi --prompt`.
- Confirm with:

```powershell
kimi --help
```

## Attempt Has Changed Files But Empty Patch

This happens when Kimi creates only new untracked files and patch generation uses plain `git diff`.

Fix:

- Ensure the executor marks untracked files intent-to-add before generating the patch.
- The expected behavior is equivalent to:

```powershell
git add -N -- <new-files>
git diff --binary --no-ext-diff
```

## `context_pack_id differs from current repository context`

The repository changed between context pack creation and task execution.

Fix:

1. Call `create_context_pack` again.
2. Use the returned `context_pack_id` in the `TASK_CARD`.
3. Retry only if the repository state is expected.

## `human_confirmation_required`

The executor detected a condition Codex must not auto-accept, such as:

- dependency file changes
- scope expansion
- unlisted command request
- stale context

Codex should ask the user, then apply, retry, discard, or fall back based on the answer.

## MCP Transport Closed After Restart

If you stop the MCP server process manually, the current Codex session may not reconnect automatically.

Fix:

- Refresh or restart the Codex session/plugin host.
- Then call a lightweight tool such as `create_context_pack` to confirm connectivity.
