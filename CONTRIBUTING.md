# Contributing

This project is a Codex plugin plus MCP server. Changes should preserve the supervisor/worker boundary:

- Codex plans, reviews, accepts, and falls back.
- Kimi implements only inside isolated worktrees.
- Attempts must be reviewable from logs, changed files, and patch content.

## Development Setup

Requirements:

- Python 3.10+
- Git
- Kimi Code CLI
- `pytest`

Run tests:

```powershell
python -m pytest tests/test_kimi_executor_server.py -v
```

Run a syntax check:

```powershell
python -m py_compile mcp/kimi_executor_server.py
```

## Change Guidelines

- Add tests for every behavior change in `mcp/kimi_executor_server.py`.
- Keep command policy conservative.
- Do not weaken scope checks, dependency-change confirmation, or patch review requirements.
- Keep Kimi-facing prompts free of dynamic audit metadata such as cache keys, worktree paths, and repo hashes.
- Do not commit `.codex/`, pytest caches, local virtual environments, or machine-specific paths.

## Pull Request Checklist

- Tests pass.
- README or docs are updated for user-visible behavior changes.
- No local machine paths or secrets are committed.
- New failure modes have explicit `failure_type` handling.
