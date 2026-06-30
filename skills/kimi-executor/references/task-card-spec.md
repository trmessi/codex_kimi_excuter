# TASK_CARD Spec

`TASK_CARD` is the handoff contract from Codex to Kimi Code. Codex must create it before calling `run_kimi_task`.

The MCP interface requires a structured JSON object. Markdown is allowed only as a display or authoring format.

## Required Object

```json
{
  "task_id": "fix-widget-timeout",
  "goal": "Fix the widget timeout regression.",
  "scope": {
    "allowed_paths": ["src/widgets/**", "tests/widgets/**"],
    "denied_paths": [".codex/**", ".git/**"]
  },
  "non_goals": ["Do not redesign widget state management."],
  "context_pack_id": "current-context-pack-id",
  "required_changes": ["Handle timeout cancellation correctly."],
  "allowed_commands": [["python", "-m", "pytest", "tests/widgets"]],
  "acceptance_criteria": ["Relevant widget tests pass.", "Diff stays in scope."],
  "risk_level": "medium",
  "rollback_policy": "discard isolated attempt if review fails",
  "human_confirmation_rules": [
    "Require confirmation for dependency changes.",
    "Require confirmation for scope expansion."
  ]
}
```

## Guidance

- Keep the task card specific enough that Kimi does not need to reinterpret the requirement.
- Prefer tight scope.
- Include exact test commands when known.
- Use `create_context_pack` to get the current `context_pack_id` before calling `run_kimi_task`.
- State unknowns explicitly instead of leaving Kimi to guess.
- `context_pack_id` is used by MCP/Codex for freshness checks. It should not be included in Kimi-facing prompt payloads.
