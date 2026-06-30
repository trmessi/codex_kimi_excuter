from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))

import kimi_executor_server as server  # noqa: E402


def init_repo(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "src").mkdir()
    (path / "tests").mkdir()
    (path / "src" / "file.txt").write_text("before\n", encoding="utf-8")
    (path / "tests" / "test_file.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def make_context(repo: Path, partial_card: dict[str, object] | None = None) -> str:
    response = server.tool_create_context_pack({"repo_path": str(repo), "task_card": partial_card} if partial_card else {"repo_path": str(repo)})
    payload = json.loads(response["content"][0]["text"])
    return payload["context_pack_id"]


def task_card(repo: Path, **overrides: object) -> dict[str, object]:
    card: dict[str, object] = {
        "task_id": "task-1",
        "goal": "Update src file.",
        "scope": {"allowed_paths": ["src/**"], "denied_paths": [".codex/**", ".git/**"]},
        "non_goals": ["Do not edit tests."],
        "context_pack_id": "",
        "required_changes": ["Change src/file.txt."],
        "allowed_commands": [["python", "-m", "pytest"]],
        "acceptance_criteria": ["src/file.txt changed", "diff stays in scope"],
        "risk_level": "low",
        "rollback_policy": "discard isolated attempt",
        "human_confirmation_rules": ["confirm dependency changes"],
    }
    card.update(overrides)
    if not card["context_pack_id"]:
        card["context_pack_id"] = make_context(repo, card)
    return card


def fake_kimi(path: Path, mode: str) -> str:
    script = path / f"fake_kimi_{mode}.py"
    if mode == "success":
        body = "from pathlib import Path\nPath('src/file.txt').write_text('after\\n', encoding='utf-8')\nprint('{\"changed_files\":[\"src/file.txt\"]}')\n"
    elif mode == "new_file":
        body = "from pathlib import Path\nPath('src/new.txt').write_text('new\\n', encoding='utf-8')\nprint('{\"changed_files\":[\"src/new.txt\"]}')\n"
    elif mode == "no_diff":
        body = "print('{\"changed_files\":[]}')\n"
    elif mode == "scope":
        body = "from pathlib import Path\nPath('tests/test_file.py').write_text('def test_bad():\\n    assert True\\n', encoding='utf-8')\nprint('{\"changed_files\":[\"tests/test_file.py\"]}')\n"
    elif mode == "dep":
        body = "from pathlib import Path\nPath('package.json').write_text('{\"scripts\":{\"test\":\"echo ok\"}}', encoding='utf-8')\nprint('{\"changed_files\":[\"package.json\"]}')\n"
    elif mode == "fail":
        body = "import sys\nprint('failed')\nsys.exit(2)\n"
    else:
        raise AssertionError(mode)
    script.write_text(body, encoding="utf-8")
    return f"{sys.executable} {script}"


def payload(response: dict[str, object]) -> dict[str, object]:
    return json.loads(response["content"][0]["text"])  # type: ignore[index]


def test_tools_list_contains_final_tools() -> None:
    names = {tool["name"] for tool in server.list_tools()}
    assert {
        "create_context_pack",
        "run_kimi_task",
        "inspect_attempt",
        "run_project_tests",
        "apply_attempt_patch",
        "discard_attempt",
        "get_git_diff",
    }.issubset(names)


def test_markdown_task_card_is_rejected(tmp_path: Path) -> None:
    init_repo(tmp_path)
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": "# TASK_CARD"}))
    assert result["status"] == "invalid_task_card"
    assert result["failure_type"] == "invalid_task_card"


def test_missing_required_task_fields_are_rejected(tmp_path: Path) -> None:
    init_repo(tmp_path)
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": {"task_id": "x"}}))
    assert result["status"] == "invalid_task_card"
    assert any("scope" in risk for risk in result["risks"])


def test_context_pack_cache_hits_for_same_repo_state(tmp_path: Path) -> None:
    init_repo(tmp_path)
    first = payload(server.tool_create_context_pack({"repo_path": str(tmp_path)}))
    second = payload(server.tool_create_context_pack({"repo_path": str(tmp_path)}))
    assert first["cache_key"] == second["cache_key"]
    assert second["cache_hit"] is True


def test_context_pack_invalidates_after_file_change(tmp_path: Path) -> None:
    init_repo(tmp_path)
    first = payload(server.tool_create_context_pack({"repo_path": str(tmp_path)}))
    (tmp_path / "src" / "file.txt").write_text("changed\n", encoding="utf-8")
    second = payload(server.tool_create_context_pack({"repo_path": str(tmp_path)}))
    assert first["cache_key"] != second["cache_key"]


def test_command_policy_denies_destructive_command(tmp_path: Path) -> None:
    init_repo(tmp_path)
    command = ["rm", "-rf", "src"]
    result = server.evaluate_command_policy(command, task_card(tmp_path, allowed_commands=[command]), server.normalize_policy({}))
    assert result["decision"] == "deny"


def test_run_project_tests_requires_confirmation_for_unlisted_command(tmp_path: Path) -> None:
    init_repo(tmp_path)
    result = payload(server.tool_run_project_tests({"repo_path": str(tmp_path), "test_command": ["python", "-c", "print(1)"]}))
    assert result["status"] == "human_confirmation_required"


def test_run_project_tests_allows_whitelisted_command(tmp_path: Path) -> None:
    init_repo(tmp_path)
    result = payload(
        server.tool_run_project_tests(
            {
                "repo_path": str(tmp_path),
                "test_command": ["python", "-m", "pytest"],
                "timeout_seconds": 60,
            }
        )
    )
    assert result["failure_type"] == "success"
    assert result["test_result"]["passed"] is True


def test_successful_attempt_uses_isolated_worktree_and_patch(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "success"))
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-success"}))
    assert result["status"] == "success"
    assert result["changed_files"] == ["src/file.txt"]
    assert Path(result["worktree_path"]).exists()
    assert Path(result["patch_path"]).exists()
    assert (tmp_path / "src" / "file.txt").read_text(encoding="utf-8") == "before\n"
    patch = Path(result["patch_path"]).read_text(encoding="utf-8")
    assert "+after" in patch


def test_run_kimi_task_uses_current_prompt_flag(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "success"))
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-prompt"}))
    command = result["commands_run"][0]
    assert "--prompt" in command
    assert "--print" not in command


def test_successful_attempt_patch_includes_untracked_files(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "new_file"))
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-new-file"}))
    assert result["status"] == "success"
    assert result["changed_files"] == ["src/new.txt"]
    patch = Path(result["patch_path"]).read_text(encoding="utf-8")
    assert "diff --git a/src/new.txt b/src/new.txt" in patch
    assert "+new" in patch


def test_apply_attempt_patch_changes_source_repo(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "success"))
    server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-apply"})
    result = payload(server.tool_apply_attempt_patch({"repo_path": str(tmp_path), "attempt_id": "a-apply"}))
    assert result["status"] == "success"
    assert (tmp_path / "src" / "file.txt").read_text(encoding="utf-8") == "after\n"


def test_apply_attempt_patch_adds_untracked_files_to_source_repo(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "new_file"))
    server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-apply-new"})
    result = payload(server.tool_apply_attempt_patch({"repo_path": str(tmp_path), "attempt_id": "a-apply-new"}))
    assert result["status"] == "success"
    assert (tmp_path / "src" / "new.txt").read_text(encoding="utf-8") == "new\n"


def test_discard_attempt_removes_worktree(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "success"))
    attempt = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-discard"}))
    worktree_path = Path(attempt["worktree_path"])
    result = payload(server.tool_discard_attempt({"repo_path": str(tmp_path), "attempt_id": "a-discard"}))
    assert result["status"] == "success"
    assert not worktree_path.exists()


def test_scope_violation_is_classified(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "scope"))
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-scope"}))
    assert result["status"] == "scope_violation"
    assert result["failure_type"] == "scope_violation"


def test_no_diff_is_classified(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "no_diff"))
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-nodiff"}))
    assert result["status"] == "no_diff"


def test_cli_error_is_classified(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "fail"))
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": task_card(tmp_path), "attempt_id": "a-fail"}))
    assert result["status"] == "cli_error"


def test_dependency_change_requires_confirmation(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "dep"))
    card = task_card(tmp_path, scope={"allowed_paths": ["src/**", "package.json"], "denied_paths": []})
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": card, "attempt_id": "a-dep"}))
    assert result["status"] == "human_confirmation_required"
    assert result["confirmation_request"]["reason"] == "dependency files changed"


def test_context_pack_mismatch_requires_confirmation(tmp_path: Path, monkeypatch) -> None:
    init_repo(tmp_path)
    monkeypatch.setenv("KIMI_CLI_COMMAND", fake_kimi(tmp_path, "success"))
    card = task_card(tmp_path, context_pack_id="stale")
    result = payload(server.tool_run_kimi_task({"repo_path": str(tmp_path), "task_card": card, "attempt_id": "a-stale"}))
    assert result["status"] == "human_confirmation_required"


def test_kimi_prompt_omits_dynamic_audit_fields(tmp_path: Path) -> None:
    init_repo(tmp_path)
    card = task_card(tmp_path)
    context = server.create_context_pack_payload(str(tmp_path), card, server.normalize_policy({}))
    prompt = server.render_kimi_prompt(card, context)
    rendered = json.loads(prompt)
    assert "task" in rendered
    assert "task_card" not in rendered
    assert "context_pack" not in rendered
    assert "context_pack_id" not in prompt
    assert "cache_key" not in prompt
    assert "repo_head" not in prompt
    assert "file_hashes" not in prompt
    assert "diff_summary" not in prompt
    assert rendered["task"]["task_id"] == "task-1"
    assert rendered["task"]["allowed_commands"] == [["python", "-m", "pytest"]]


def test_reset_kimi_changes_requires_attempt_id(tmp_path: Path) -> None:
    init_repo(tmp_path)
    result = payload(server.tool_reset_kimi_changes({"repo_path": str(tmp_path)}))
    assert result["status"] == "human_confirmation_required"
