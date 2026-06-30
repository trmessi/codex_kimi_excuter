# Codex Kimi Executor

Codex Kimi Executor is a Codex plugin that lets Codex supervise implementation while Kimi Code works as a scoped execution worker.

Codex owns planning, task boundaries, orchestration, review, acceptance, and fallback. Kimi receives a structured `TASK_CARD`, runs inside an isolated git worktree, and returns attempt metadata through MCP tools.

This repository contains:

- a Codex skill that teaches the orchestration workflow
- an MCP server that creates isolated worktrees and attempt logs
- tool contracts for Codex-facing operations
- policy references, prompt templates, and tests

## Why This Exists

Delegating implementation to another coding agent is only useful when the supervisor keeps control of scope and acceptance. This plugin makes that boundary explicit:

- Kimi can implement only inside a temporary worktree.
- Codex must inspect diffs and logs before applying anything.
- Scope violations and dependency changes require confirmation.
- Failed attempts can be discarded without touching the source checkout.

## Requirements

- Codex with plugin/MCP support
- Python 3.10+
- Kimi Code CLI on `PATH`
- Git
- `pytest` for tests

Kimi Code CLI 0.19.x uses `--prompt` for non-interactive execution. The executor calls that flag directly.

## Repository Structure

```text
.codex-plugin/plugin.json
.mcp.json
skills/kimi-executor/
  SKILL.md
  references/
  scripts/
mcp/kimi_executor_server.py
mcp/tools/
templates/
config/default-policy.yaml
tests/
```

## Installation

Install or link this repository as a Codex plugin according to your Codex plugin workflow. The plugin manifest is:

```text
.codex-plugin/plugin.json
```

The MCP server config is:

```text
.mcp.json
```

Default MCP config:

```json
{
  "mcpServers": {
    "kimi_executor": {
      "command": "python",
      "args": ["./mcp/kimi_executor_server.py"],
      "env": {
        "KIMI_CLI_COMMAND": "kimi"
      }
    }
  }
}
```

Set `KIMI_CLI_COMMAND` if your Kimi executable has a different name or needs wrapper arguments.

## Workflow

1. User asks Codex to use `kimi-executor`.
2. Codex calls `create_context_pack`.
3. Codex creates a structured `TASK_CARD`.
4. Codex calls `run_kimi_task`.
5. MCP server creates an isolated `git worktree` and temporary branch.
6. MCP server invokes Kimi Code CLI using `KIMI_CLI_COMMAND`.
7. MCP server returns changed files, patch path, diff summary, command logs, failure type, and confirmation requests.
8. Codex reviews the patch and tests.
9. Codex applies the patch with `apply_attempt_patch`, discards it with `discard_attempt`, retries, or falls back to direct implementation.

See [docs/architecture.md](docs/architecture.md) for the component model.

## Codex Orchestration Contract

There is intentionally no `python -m codex_kimi_executor run ...` entrypoint. The orchestrator is Codex itself, guided by `skills/kimi-executor/SKILL.md` and `skills/kimi-executor/references/orchestration-policy.md`.

Codex should follow this control flow:

```text
create_context_pack
-> build structured TASK_CARD
-> run_kimi_task
-> inspect_attempt when needed
-> review patch and logs
-> run_project_tests when needed
-> apply_attempt_patch or discard_attempt
-> fallback to Codex direct implementation when required
```

Fallback is also a Codex behavior. The MCP server reports `failure_type`; Codex decides whether to retry, ask the user, discard, or implement directly.

## MCP Tools

- `create_context_pack(repo_path, task_card, policy)`
- `run_kimi_task(task_card, repo_path, policy)`
- `inspect_attempt(repo_path, attempt_id)`
- `apply_attempt_patch(repo_path, attempt_id)`
- `discard_attempt(repo_path, attempt_id)`
- `get_git_diff(repo_path)`
- `run_project_tests(repo_path, test_command)`
- `inspect_changed_files(repo_path)`
- `reset_kimi_changes(repo_path, attempt_id)` compatibility alias for discarding isolated attempts

## TASK_CARD Protocol

`TASK_CARD` is a structured protocol, not Markdown input:

```json
{
  "task_id": "fix-widget-timeout",
  "goal": "Fix the widget timeout regression.",
  "scope": {
    "allowed_paths": ["src/widgets/**", "tests/widgets/**"],
    "denied_paths": [".codex/**", ".git/**"]
  },
  "non_goals": ["Do not redesign widget state management."],
  "context_pack_id": "context-pack-id-from-create-context-pack",
  "required_changes": ["Handle timeout cancellation correctly."],
  "allowed_commands": [["python", "-m", "pytest", "tests/widgets"]],
  "acceptance_criteria": ["Relevant tests pass.", "Diff stays in scope."],
  "risk_level": "medium",
  "rollback_policy": "discard isolated attempt if review fails",
  "human_confirmation_rules": ["Confirm dependency changes.", "Confirm scope expansion."]
}
```

See [skills/kimi-executor/references/task-card-spec.md](skills/kimi-executor/references/task-card-spec.md) for details.

## Safety Model

- Kimi does not run in the source worktree.
- Every attempt gets an isolated worktree and temporary branch.
- Command execution is checked against an allowlist.
- Scope violations, denied commands, missing diffs, invalid task cards, and acceptance failures are classified separately.
- Dependency changes, sensitive file edits, scope expansion, and unlisted commands return `human_confirmation_required`.
- Attempts produce structured logs under `.codex/kimi-executor/`.
- Kimi prompt payload is intentionally minimal. Dynamic audit fields such as `context_pack_id`, `cache_key`, `repo_head`, `file_hashes`, `diff_summary`, temporary paths, and log paths stay in MCP/Codex metadata instead of being sent to Kimi.
- Patch generation includes new untracked files by marking them intent-to-add before generating a binary-safe git diff.

## Configuration

The plugin MCP config is in `.mcp.json`.

```json
{
  "mcpServers": {
    "kimi_executor": {
      "command": "python",
      "args": ["./mcp/kimi_executor_server.py"],
      "env": {
        "KIMI_CLI_COMMAND": "kimi"
      }
    }
  }
}
```

Set `KIMI_CLI_COMMAND` if your Kimi Code CLI is installed under another executable name or requires fixed arguments.

## Troubleshooting

See [docs/troubleshooting.md](docs/troubleshooting.md).

Common issues:

- `unknown option '--print'`: install/use a current plugin version. Kimi Code CLI 0.19.x expects `--prompt`.
- `no patch content` when Kimi created new files: ensure the executor includes the untracked-file patch fix.
- `context_pack_id differs`: regenerate the context pack and retry with the returned ID.
- `human_confirmation_required`: Codex must ask the user before applying or retrying.

## Validation

```bash
python -m py_compile mcp/kimi_executor_server.py
python -m pytest tests/test_kimi_executor_server.py -v
```

If you have the Codex plugin validator installed, also run it against the repository root.

## License

MIT. See [LICENSE](LICENSE).
