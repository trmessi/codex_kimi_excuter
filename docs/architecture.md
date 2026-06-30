# Architecture

Codex Kimi Executor has three layers:

1. **Codex skill**
   - Location: `skills/kimi-executor/`
   - Teaches Codex when and how to delegate implementation to Kimi.
   - Defines the supervisor workflow and review obligations.

2. **MCP server**
   - Location: `mcp/kimi_executor_server.py`
   - Exposes tools such as `create_context_pack`, `run_kimi_task`, `inspect_attempt`, `apply_attempt_patch`, and `discard_attempt`.
   - Creates isolated git worktrees and writes audit state under `.codex/kimi-executor/`.

3. **Kimi Code CLI**
   - Invoked by the MCP server through `KIMI_CLI_COMMAND`.
   - Receives a minimal JSON prompt rendered from the stable parts of `TASK_CARD`.
   - Runs in the isolated worktree, not the source checkout.

## Data Flow

```text
User request
-> Codex reads repository context
-> Codex creates TASK_CARD
-> MCP creates context pack
-> MCP creates isolated worktree
-> MCP invokes Kimi Code CLI
-> Kimi modifies isolated worktree
-> MCP records changed files, patch, logs, and failure type
-> Codex reviews
-> Codex applies or discards
```

## Attempt State

Attempt state is stored under:

```text
.codex/kimi-executor/
  attempts/
  cache/
  logs/
  patches/
  worktrees/
```

This directory is local runtime state and should not be committed.

## Patch Generation

Patch generation must include both tracked modifications and new files. The executor marks untracked files with `git add -N` before running `git diff --binary --no-ext-diff`. This keeps the worktree reviewable without staging or committing Kimi's output.

## Acceptance

An attempt is not accepted merely because Kimi exits successfully. Codex must verify:

- changed files stay in scope
- patch content exists
- required commands ran or were explicitly blocked
- tests are not weakened
- no secrets or local-only artifacts were added
- confirmation requirements are resolved
