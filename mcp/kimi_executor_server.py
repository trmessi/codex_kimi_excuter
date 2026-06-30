#!/usr/bin/env python3
"""MCP stdio server for controlled Kimi Code execution."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any


SERVER_NAME = "codex-kimi-executor"
SERVER_VERSION = "0.2.0"
POLICY_VERSION = "2026-06-24.1"

VALID_FAILURE_TYPES = {
    "success",
    "timeout",
    "cli_error",
    "test_failed",
    "scope_violation",
    "command_denied",
    "no_diff",
    "invalid_task_card",
    "invalid_report",
    "acceptance_failed",
    "human_confirmation_required",
    "internal_error",
}

DEFAULT_DENIED_PATHS = [
    ".codex/**",
    ".git/**",
    ".mcp.json",
    ".codex-plugin/**",
    "config/default-policy.yaml",
    "mcp/kimi_executor_server.py",
    "skills/kimi-executor/**",
]

DEFAULT_ALLOWED_COMMAND_PREFIXES = [
    ["git", "status"],
    ["git", "diff"],
    ["git", "show"],
    ["git", "rev-parse"],
    ["python", "-m", "pytest"],
    ["pytest"],
    ["npm", "test"],
    ["npm", "run", "test"],
    ["npm", "run", "lint"],
    ["npm", "run", "build"],
]

DESTRUCTIVE_COMMANDS = {
    "rm",
    "rmdir",
    "del",
    "erase",
    "move",
    "mv",
    "chmod",
    "chown",
    "curl",
    "wget",
    "ssh",
    "scp",
    "pip",
    "npm",
    "pnpm",
    "yarn",
}

SENSITIVE_PATH_PATTERNS = [
    ".env",
    ".env.*",
    "**/.env",
    "**/.env.*",
    "**/*secret*",
    "**/*credential*",
    "**/*token*",
    "**/id_rsa",
]


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def make_text_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json_dumps(payload)}]}


def now_ms() -> int:
    return int(time.time() * 1000)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def stable_hash(value: Any) -> str:
    return sha256_text(json_dumps(value))


def run_command(command: list[str], cwd: str, timeout_seconds: int | None = None) -> dict[str, Any]:
    started = time.time()
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
        return {
            "status": "success" if result.returncode == 0 else "failed",
            "command": command,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "duration_seconds": round(time.time() - started, 3),
        }
    except FileNotFoundError as exc:
        return {
            "status": "cli_error",
            "command": command,
            "returncode": None,
            "stdout": "",
            "stderr": str(exc),
            "duration_seconds": round(time.time() - started, 3),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "status": "timeout",
            "command": command,
            "returncode": None,
            "stdout": exc.stdout or "",
            "stderr": exc.stderr or "",
            "duration_seconds": round(time.time() - started, 3),
        }


def require_repo(repo_path: str) -> str:
    path = Path(repo_path).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise ValueError(f"repo_path is not a directory: {repo_path}")
    result = run_command(["git", "rev-parse", "--show-toplevel"], str(path))
    if result["status"] != "success":
        raise ValueError(f"repo_path is not a git repository: {repo_path}")
    return str(Path(result["stdout"].strip()).resolve())


def git(repo_path: str, *args: str, timeout_seconds: int | None = None) -> dict[str, Any]:
    return run_command(["git", *args], repo_path, timeout_seconds)


def git_stdout(repo_path: str, *args: str) -> str:
    result = git(repo_path, *args)
    return result["stdout"].strip() if result["status"] == "success" else ""


def repo_head(repo_path: str) -> str:
    return git_stdout(repo_path, "rev-parse", "HEAD")


def current_branch(repo_path: str) -> str:
    branch = git_stdout(repo_path, "branch", "--show-current")
    return branch or "HEAD"


def relpath(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def changed_files(repo_path: str) -> list[str]:
    result = git(repo_path, "status", "--porcelain=v1")
    files: list[str] = []
    for line in result["stdout"].splitlines():
        if not line:
            continue
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        files.append(path.replace("\\", "/"))
    return sorted(set(files))


def git_diff(repo_path: str) -> str:
    return git(repo_path, "diff", "--binary", "--no-ext-diff")["stdout"]


def diff_summary(repo_path: str) -> str:
    return git(repo_path, "diff", "--stat", "--no-ext-diff")["stdout"].strip()


def untracked_files(repo_path: str) -> list[str]:
    result = git(repo_path, "status", "--porcelain=v1")
    files: list[str] = []
    for line in result["stdout"].splitlines():
        if line.startswith("?? "):
            files.append(line[3:].replace("\\", "/"))
    return sorted(set(files))


def ensure_state_dirs(repo_path: str) -> dict[str, Path]:
    root = Path(repo_path)
    base = root / ".codex" / "kimi-executor"
    paths = {
        "base": base,
        "attempts": base / "attempts",
        "logs": base / "logs",
        "patches": base / "patches",
        "cache": base / "cache",
        "worktrees": base / "worktrees",
    }
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    return paths


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json_dumps(payload), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_attempt_log(repo_path: str, attempt_id: str, event: dict[str, Any]) -> str:
    paths = ensure_state_dirs(repo_path)
    event = {"timestamp_ms": now_ms(), **event}
    path = paths["logs"] / f"{attempt_id}.json"
    write_json(path, event)
    return str(path)


def save_attempt(repo_path: str, attempt_id: str, payload: dict[str, Any]) -> str:
    path = ensure_state_dirs(repo_path)["attempts"] / f"{attempt_id}.json"
    write_json(path, payload)
    return str(path)


def load_attempt(repo_path: str, attempt_id: str) -> dict[str, Any]:
    path = ensure_state_dirs(repo_path)["attempts"] / f"{attempt_id}.json"
    if not path.exists():
        raise ValueError(f"attempt not found: {attempt_id}")
    return read_json(path)


def parse_cli_command() -> list[str]:
    return [part.strip("\"'") for part in shlex.split(os.environ.get("KIMI_CLI_COMMAND", "kimi"), posix=os.name != "nt")]


def normalize_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    policy = policy or {}
    kimi_policy = policy.get("kimi", {}) if isinstance(policy.get("kimi", {}), dict) else {}
    command_policy = policy.get("commands", {}) if isinstance(policy.get("commands", {}), dict) else {}
    cache_policy = policy.get("cache", {}) if isinstance(policy.get("cache", {}), dict) else {}
    confirmation_policy = policy.get("confirmation", {}) if isinstance(policy.get("confirmation", {}), dict) else {}
    review_policy = policy.get("review", {}) if isinstance(policy.get("review", {}), dict) else {}
    return {
        "policy_version": str(policy.get("policy_version", POLICY_VERSION)),
        "kimi": {
            "timeout_minutes": int(kimi_policy.get("timeout_minutes", policy.get("timeout_minutes", 30))),
            "max_attempts": int(kimi_policy.get("max_attempts", 2)),
            "require_task_card": bool(kimi_policy.get("require_task_card", True)),
        },
        "commands": {
            "allowed_prefixes": command_policy.get("allowed_prefixes", DEFAULT_ALLOWED_COMMAND_PREFIXES),
            "denied_programs": command_policy.get("denied_programs", sorted(DESTRUCTIVE_COMMANDS)),
            "require_confirmation_for_unlisted": bool(command_policy.get("require_confirmation_for_unlisted", True)),
            "require_confirmation_for_dependency_changes": bool(command_policy.get("require_confirmation_for_dependency_changes", True)),
        },
        "cache": {
            "enabled": bool(cache_policy.get("enabled", True)),
        },
        "confirmation": {
            "return_required": bool(confirmation_policy.get("return_required", True)),
        },
        "review": {
            "reject_without_actual_diff": bool(review_policy.get("reject_without_actual_diff", True)),
            "reject_scope_violation": bool(review_policy.get("reject_scope_violation", True)),
            "reject_missing_acceptance_evidence": bool(review_policy.get("reject_missing_acceptance_evidence", True)),
        },
    }


def normalize_task_card(task_card: Any) -> dict[str, Any]:
    if isinstance(task_card, str):
        raise ValueError("task_card must be a structured object, not Markdown or plain text")
    if not isinstance(task_card, dict):
        raise ValueError("task_card must be an object")
    return task_card


def validate_task_card(task_card: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = [
        "task_id",
        "goal",
        "scope",
        "non_goals",
        "context_pack_id",
        "required_changes",
        "allowed_commands",
        "acceptance_criteria",
        "risk_level",
        "rollback_policy",
        "human_confirmation_rules",
    ]
    for field in required:
        if field not in task_card:
            errors.append(f"missing required field: {field}")
    scope = task_card.get("scope")
    if not isinstance(scope, dict):
        errors.append("scope must be an object")
    else:
        if not isinstance(scope.get("allowed_paths"), list) or not scope.get("allowed_paths"):
            errors.append("scope.allowed_paths must be a non-empty array")
        if not isinstance(scope.get("denied_paths"), list):
            errors.append("scope.denied_paths must be an array")
    for field in ["required_changes", "allowed_commands", "acceptance_criteria", "human_confirmation_rules"]:
        if field in task_card and not isinstance(task_card.get(field), list):
            errors.append(f"{field} must be an array")
    if isinstance(task_card.get("allowed_commands"), list) and not task_card.get("allowed_commands"):
        errors.append("allowed_commands must not be empty")
    if isinstance(task_card.get("acceptance_criteria"), list) and not task_card.get("acceptance_criteria"):
        errors.append("acceptance_criteria must not be empty")
    return errors


def failure_result(failure_type: str, message: str, **extra: Any) -> dict[str, Any]:
    status = failure_type if failure_type in VALID_FAILURE_TYPES else "internal_error"
    return {
        "status": status,
        "failure_type": failure_type,
        "risks": [message] if message else [],
        **extra,
    }


def command_prefix_allowed(command: list[str], allowed_prefixes: list[list[str]]) -> bool:
    lowered = [part.lower() for part in command]
    for prefix in allowed_prefixes:
        normalized = [str(part).lower() for part in prefix]
        if lowered[: len(normalized)] == normalized:
            return True
    return False


def normalize_command(command: str | list[str]) -> list[str]:
    if isinstance(command, str):
        return [part.strip("\"'") for part in shlex.split(command, posix=os.name != "nt")]
    if isinstance(command, list):
        return [str(part) for part in command]
    raise ValueError("command must be a string or array")


def evaluate_command_policy(command: list[str], task_card: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    if not command:
        return {"decision": "deny", "reason": "empty command"}
    program = command[0].lower()
    denied_programs = {str(item).lower() for item in policy["commands"]["denied_programs"]}
    default_allowed_prefixes = policy["commands"]["allowed_prefixes"]
    task_allowed_prefixes = [normalize_command(item) for item in task_card.get("allowed_commands", [])]
    if program in denied_programs and not command_prefix_allowed(command, default_allowed_prefixes):
        return {"decision": "deny", "reason": f"program is denied by default: {program}"}
    allowed_prefixes = [*task_allowed_prefixes, *default_allowed_prefixes]
    if command_prefix_allowed(command, allowed_prefixes):
        return {"decision": "allow", "reason": "command matches allowlist"}
    if policy["commands"]["require_confirmation_for_unlisted"]:
        return {"decision": "confirm", "reason": "command is not in allowlist"}
    return {"decision": "deny", "reason": "command is not in allowlist"}


def path_matches(path: str, patterns: list[str]) -> bool:
    normalized = path.replace("\\", "/").lstrip("/")
    return any(fnmatch.fnmatch(normalized, pattern.replace("\\", "/")) for pattern in patterns)


def scope_violations(files: list[str], task_card: dict[str, Any]) -> list[str]:
    scope = task_card.get("scope", {})
    allowed = [str(item).replace("\\", "/") for item in scope.get("allowed_paths", [])]
    denied = [str(item).replace("\\", "/") for item in scope.get("denied_paths", [])]
    denied.extend(DEFAULT_DENIED_PATHS)
    violations = []
    for file_path in files:
        if path_matches(file_path, denied):
            violations.append(file_path)
            continue
        if not path_matches(file_path, allowed):
            violations.append(file_path)
    return sorted(set(violations))


def sensitive_changes(files: list[str]) -> list[str]:
    return [file_path for file_path in files if path_matches(file_path, SENSITIVE_PATH_PATTERNS)]


def dependency_changes(files: list[str]) -> list[str]:
    names = {
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "requirements.txt",
        "pyproject.toml",
        "poetry.lock",
        "Pipfile",
        "Pipfile.lock",
    }
    return [file_path for file_path in files if Path(file_path).name in names]


def list_tracked_files(repo_path: str, patterns: list[str] | None = None) -> list[str]:
    result = git(repo_path, "ls-files")
    files = [line.strip().replace("\\", "/") for line in result["stdout"].splitlines() if line.strip()]
    if patterns:
        files = [file_path for file_path in files if path_matches(file_path, patterns)]
    return sorted(files)


def file_hashes(repo_path: str, files: list[str]) -> dict[str, str]:
    root = Path(repo_path)
    hashes: dict[str, str] = {}
    for file_path in files:
        path = root / file_path
        if path.exists() and path.is_file():
            hashes[file_path] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def create_context_pack_payload(repo_path: str, task_card: dict[str, Any] | None, policy: dict[str, Any]) -> dict[str, Any]:
    allowed_paths = None
    if task_card:
        allowed_paths = [str(item) for item in task_card.get("scope", {}).get("allowed_paths", [])]
    files = list_tracked_files(repo_path, allowed_paths)
    hashes = file_hashes(repo_path, files)
    visible_changes = [file_path for file_path in changed_files(repo_path) if not path_matches(file_path, [".codex/**"])]
    context_body = {
        "repo_path": repo_path,
        "repo_head": repo_head(repo_path),
        "current_branch": current_branch(repo_path),
        "policy_version": policy["policy_version"],
        "allowed_paths": allowed_paths or [],
        "file_hashes": hashes,
        "test_command_candidates": infer_test_commands(repo_path),
        "working_tree_changed_files": visible_changes,
        "diff_summary": diff_summary(repo_path),
    }
    context_hash = stable_hash(context_body)
    cache_key = stable_hash(
        {
            "repo_head": context_body["repo_head"],
            "file_hashes": hashes,
            "policy_version": policy["policy_version"],
            "task_shape_hash": stable_hash(task_shape(task_card)) if task_card else "",
            "context_pack_hash": context_hash,
        }
    )
    return {
        "context_pack_id": context_hash[:16],
        "cache_key": cache_key,
        "cache_hit": False,
        "context": context_body,
    }


def infer_test_commands(repo_path: str) -> list[list[str]]:
    root = Path(repo_path)
    candidates: list[list[str]] = []
    if (root / "pytest.ini").exists() or (root / "pyproject.toml").exists() or (root / "tests").exists():
        candidates.append(["python", "-m", "pytest"])
    if (root / "package.json").exists():
        candidates.append(["npm", "test"])
    return candidates


def task_shape(task_card: dict[str, Any] | None) -> dict[str, Any]:
    if not task_card:
        return {}
    return {
        "goal": task_card.get("goal", ""),
        "scope": task_card.get("scope", {}),
        "required_changes": task_card.get("required_changes", []),
        "acceptance_criteria": task_card.get("acceptance_criteria", []),
        "risk_level": task_card.get("risk_level", ""),
    }


def save_context_pack(repo_path: str, payload: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    paths = ensure_state_dirs(repo_path)
    cache_path = paths["cache"] / f"{payload['cache_key']}.json"
    payload = dict(payload)
    if policy["cache"]["enabled"] and cache_path.exists():
        cached = read_json(cache_path)
        cached["cache_hit"] = True
        return cached
    write_json(cache_path, payload)
    return payload


def create_worktree(repo_path: str, attempt_id: str) -> dict[str, Any]:
    paths = ensure_state_dirs(repo_path)
    branch_name = f"codex-kimi/{attempt_id}"
    worktree_path = paths["worktrees"] / attempt_id
    result = git(repo_path, "worktree", "add", "-b", branch_name, str(worktree_path), "HEAD", timeout_seconds=120)
    if result["status"] != "success":
        raise RuntimeError(f"failed to create worktree: {result['stderr'] or result['stdout']}")
    return {"branch_name": branch_name, "worktree_path": str(worktree_path)}


def remove_worktree(repo_path: str, worktree_path: str, branch_name: str | None = None) -> dict[str, Any]:
    result = git(repo_path, "worktree", "remove", "--force", worktree_path, timeout_seconds=120)
    branch_result = {"status": "success", "command": []}
    if branch_name:
        branch_result = git(repo_path, "branch", "-D", branch_name, timeout_seconds=120)
    return {"worktree_remove": result, "branch_delete": branch_result}


def kimi_task_payload(task_card: dict[str, Any], context_pack: dict[str, Any]) -> dict[str, Any]:
    scope = task_card.get("scope", {})
    return {
        "task_id": task_card.get("task_id", ""),
        "goal": task_card.get("goal", ""),
        "scope": {
            "allowed_paths": scope.get("allowed_paths", []),
            "denied_paths": scope.get("denied_paths", []),
        },
        "non_goals": task_card.get("non_goals", []),
        "required_changes": task_card.get("required_changes", []),
        "allowed_commands": task_card.get("allowed_commands", []),
        "acceptance_criteria": task_card.get("acceptance_criteria", []),
        "risk_level": task_card.get("risk_level", ""),
        "human_confirmation_rules": task_card.get("human_confirmation_rules", []),
        "test_command_candidates": context_pack["context"]["test_command_candidates"],
    }


def render_kimi_prompt(task_card: dict[str, Any], context_pack: dict[str, Any]) -> str:
    stable_prompt = {
        "role": "Kimi Code implementation executor",
        "rules": [
            "Follow TASK_CARD exactly.",
            "Do not redesign the requirement.",
            "Stay inside allowed_paths.",
            "Do not modify denied_paths or supervisor files.",
            "Run only allowed commands. If another command is needed, report it as requiring human confirmation.",
            "Return a JSON report with changed_files, commands_run, tests, acceptance_evidence, and unresolved_risks.",
        ],
        "task": kimi_task_payload(task_card, context_pack),
    }
    return json_dumps(stable_prompt)


def write_patch(repo_path: str, attempt_id: str, worktree_path: str) -> str:
    untracked = untracked_files(worktree_path)
    if untracked:
        git(worktree_path, "add", "-N", "--", *untracked)
    patch = git_diff(worktree_path)
    patch_path = ensure_state_dirs(repo_path)["patches"] / f"{attempt_id}.patch"
    patch_path.write_text(patch, encoding="utf-8", newline="\n")
    return str(patch_path)


def acceptance_result(
    task_card: dict[str, Any],
    files: list[str],
    execution: dict[str, Any],
    patch_path: str,
    raw_log_path: str,
) -> dict[str, Any]:
    issues: list[str] = []
    if not files:
        issues.append("no changed files")
    if not Path(patch_path).exists() or Path(patch_path).read_text(encoding="utf-8") == "":
        issues.append("no patch content")
    if execution["status"] != "success":
        issues.append(f"kimi execution status is {execution['status']}")
    if not raw_log_path:
        issues.append("missing audit log")
    criteria = task_card.get("acceptance_criteria", [])
    if not criteria:
        issues.append("missing acceptance criteria")
    return {
        "passed": not issues,
        "issues": issues,
        "criteria_checked": criteria,
        "evidence_required_from_codex_review": [
            "diff implements required_changes",
            "tests are meaningful and not weakened",
            "no unrelated refactor",
        ],
    }


def confirmation_request(reason: str, details: dict[str, Any]) -> dict[str, Any]:
    return {
        "reason": reason,
        "details": details,
        "recommended_action": "Ask the user to confirm before continuing.",
    }


def result_payload(
    status: str,
    failure_type: str,
    task_id: str = "",
    attempt_id: str = "",
    worktree_path: str = "",
    changed: list[str] | None = None,
    summary: str = "",
    patch_path: str = "",
    commands_run: list[Any] | None = None,
    commands_denied: list[Any] | None = None,
    test_result: dict[str, Any] | None = None,
    acceptance: dict[str, Any] | None = None,
    confirm: dict[str, Any] | None = None,
    raw_log_path: str = "",
    risks: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "status": status,
        "failure_type": failure_type,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "worktree_path": worktree_path,
        "changed_files": changed or [],
        "diff_summary": summary,
        "patch_path": patch_path,
        "commands_run": commands_run or [],
        "commands_denied": commands_denied or [],
        "test_result": test_result or {"passed": None, "command": "", "log_path": ""},
        "acceptance_result": acceptance or {"passed": False, "issues": []},
        "confirmation_request": confirm,
        "raw_log_path": raw_log_path,
        "risks": risks or [],
    }
    if extra:
        payload.update(extra)
    return payload


def tool_create_context_pack(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    policy = normalize_policy(arguments.get("policy"))
    task_card = arguments.get("task_card")
    if task_card is not None:
        task_card = normalize_task_card(task_card)
    payload = create_context_pack_payload(repo_path, task_card, policy)
    payload = save_context_pack(repo_path, payload, policy)
    return make_text_result({"status": "success", **payload})


def tool_run_kimi_task(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    policy = normalize_policy(arguments.get("policy"))
    attempt_id = str(arguments.get("attempt_id") or uuid.uuid4().hex[:12])
    raw_task_card = arguments.get("task_card")
    task_id = ""

    try:
        task_card = normalize_task_card(raw_task_card)
        task_id = str(task_card.get("task_id", ""))
        errors = validate_task_card(task_card)
    except ValueError as exc:
        payload = result_payload("invalid_task_card", "invalid_task_card", attempt_id=attempt_id, risks=[str(exc)])
        return make_text_result(payload)

    if errors:
        payload = result_payload("invalid_task_card", "invalid_task_card", task_id=task_id, attempt_id=attempt_id, risks=errors)
        return make_text_result(payload)

    context_pack = create_context_pack_payload(repo_path, task_card, policy)
    if str(task_card["context_pack_id"]) != context_pack["context_pack_id"]:
        confirmation = confirmation_request(
            "context_pack_id differs from current repository context",
            {"provided": task_card["context_pack_id"], "current": context_pack["context_pack_id"]},
        )
        payload = result_payload(
            "human_confirmation_required",
            "human_confirmation_required",
            task_id=task_id,
            attempt_id=attempt_id,
            confirm=confirmation,
            risks=["Context changed since TASK_CARD was created."],
        )
        return make_text_result(payload)
    context_pack = save_context_pack(repo_path, context_pack, policy)

    denied: list[dict[str, Any]] = []
    confirmation_needed: list[dict[str, Any]] = []
    for raw_command in task_card.get("allowed_commands", []):
        command = normalize_command(raw_command)
        decision = evaluate_command_policy(command, task_card, policy)
        if decision["decision"] == "deny":
            denied.append({"command": command, "reason": decision["reason"]})
        elif decision["decision"] == "confirm":
            confirmation_needed.append({"command": command, "reason": decision["reason"]})
    if denied:
        payload = result_payload(
            "command_denied",
            "command_denied",
            task_id=task_id,
            attempt_id=attempt_id,
            commands_denied=denied,
            risks=["TASK_CARD contains denied commands."],
        )
        return make_text_result(payload)
    if confirmation_needed:
        payload = result_payload(
            "human_confirmation_required",
            "human_confirmation_required",
            task_id=task_id,
            attempt_id=attempt_id,
            commands_denied=confirmation_needed,
            confirm=confirmation_request("TASK_CARD contains commands outside the allowlist", {"commands": confirmation_needed}),
        )
        return make_text_result(payload)

    worktree: dict[str, Any] = {}
    commands_run: list[Any] = []
    raw_log_path = ""
    try:
        worktree = create_worktree(repo_path, attempt_id)
        worktree_path = worktree["worktree_path"]
        prompt = render_kimi_prompt(task_card, context_pack)
        command = [*parse_cli_command(), "--prompt", prompt]
        execution = run_command(command, worktree_path, policy["kimi"]["timeout_minutes"] * 60)
        commands_run.append(command)
        changed = changed_files(worktree_path)
        summary = diff_summary(worktree_path)
        patch_path = write_patch(repo_path, attempt_id, worktree_path)
        violations = scope_violations(changed, task_card)
        sensitive = sensitive_changes(changed)
        deps = dependency_changes(changed)
        failure_type = "success"
        status = "success"
        risks: list[str] = []
        confirm: dict[str, Any] | None = None

        if execution["status"] == "timeout":
            status = failure_type = "timeout"
            risks.append("Kimi execution timed out.")
        elif execution["status"] == "cli_error":
            status = failure_type = "cli_error"
            risks.append("Kimi CLI could not be executed.")
        elif execution["status"] != "success":
            status = failure_type = "cli_error"
            risks.append("Kimi CLI returned a non-zero exit status.")
        elif violations:
            status = failure_type = "scope_violation"
            risks.append("Kimi modified files outside the allowed scope.")
        elif not changed:
            status = failure_type = "no_diff"
            risks.append("Kimi reported completion but produced no diff.")
        elif sensitive:
            status = failure_type = "human_confirmation_required"
            confirm = confirmation_request("sensitive files changed", {"files": sensitive})
        elif deps and policy["commands"]["require_confirmation_for_dependency_changes"]:
            status = failure_type = "human_confirmation_required"
            confirm = confirmation_request("dependency files changed", {"files": deps})

        acceptance = acceptance_result(task_card, changed, execution, patch_path, raw_log_path="pending")
        if status == "success" and not acceptance["passed"]:
            status = failure_type = "acceptance_failed"
            risks.extend(acceptance["issues"])
        raw_log_path = write_attempt_log(
            repo_path,
            attempt_id,
            {
                "task_id": task_id,
                "attempt_id": attempt_id,
                "task_card": task_card,
                "policy": policy,
                "context_pack": context_pack,
                "worktree_path": worktree_path,
                "branch_name": worktree["branch_name"],
                "commands_requested": task_card.get("allowed_commands", []),
                "commands_run": commands_run,
                "commands_denied": [],
                "execution": execution,
                "changed_files": changed,
                "diff_summary": summary,
                "failure_type": failure_type,
                "review_decision": "pending_codex_review",
                "human_confirmation_events": [confirm] if confirm else [],
            },
        )
        acceptance = acceptance_result(task_card, changed, execution, patch_path, raw_log_path)
        if status == "success" and not acceptance["passed"]:
            status = failure_type = "acceptance_failed"
            risks.extend(acceptance["issues"])
        payload = result_payload(
            status,
            failure_type,
            task_id=task_id,
            attempt_id=attempt_id,
            worktree_path=worktree_path,
            changed=changed,
            summary=summary,
            patch_path=patch_path,
            commands_run=commands_run,
            acceptance=acceptance,
            confirm=confirm,
            raw_log_path=raw_log_path,
            risks=sorted(set(risks)),
            extra={"context_pack_id": context_pack["context_pack_id"], "cache_key": context_pack["cache_key"]},
        )
        save_attempt(
            repo_path,
            attempt_id,
            {
                **payload,
                "branch_name": worktree["branch_name"],
                "source_repo_path": repo_path,
            },
        )
        return make_text_result(payload)
    except Exception as exc:
        raw_log_path = write_attempt_log(
            repo_path,
            attempt_id,
            {
                "task_id": task_id,
                "attempt_id": attempt_id,
                "policy": policy,
                "worktree": worktree,
                "failure_type": "internal_error",
                "error": str(exc),
            },
        )
        payload = result_payload(
            "internal_error",
            "internal_error",
            task_id=task_id,
            attempt_id=attempt_id,
            worktree_path=str(worktree.get("worktree_path", "")),
            raw_log_path=raw_log_path,
            risks=[str(exc)],
        )
        return make_text_result(payload)


def tool_inspect_attempt(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    attempt = load_attempt(repo_path, str(arguments["attempt_id"]))
    worktree_path = attempt.get("worktree_path", "")
    if worktree_path and Path(worktree_path).exists():
        attempt["changed_files"] = changed_files(worktree_path)
        attempt["diff_summary"] = diff_summary(worktree_path)
    return make_text_result({"status": "success", "attempt": attempt})


def tool_run_project_tests(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    policy = normalize_policy(arguments.get("policy"))
    task_card = arguments.get("task_card")
    if task_card is None:
        task_card = {
            "allowed_commands": arguments.get("allowed_commands", []),
            "scope": {"allowed_paths": ["**"], "denied_paths": []},
        }
    else:
        task_card = normalize_task_card(task_card)
    command = normalize_command(arguments.get("test_command"))
    decision = evaluate_command_policy(command, task_card, policy)
    if decision["decision"] == "deny":
        return make_text_result(
            {
                "status": "command_denied",
                "failure_type": "command_denied",
                "commands_denied": [{"command": command, "reason": decision["reason"]}],
                "test_result": {"passed": False, "command": command, "log_path": ""},
            }
        )
    if decision["decision"] == "confirm":
        return make_text_result(
            {
                "status": "human_confirmation_required",
                "failure_type": "human_confirmation_required",
                "commands_denied": [{"command": command, "reason": decision["reason"]}],
                "confirmation_request": confirmation_request("test command is outside the allowlist", {"command": command}),
                "test_result": {"passed": None, "command": command, "log_path": ""},
            }
        )
    result = run_command(command, repo_path, int(arguments.get("timeout_seconds", 1800)))
    attempt_id = str(arguments.get("attempt_id") or f"test-{uuid.uuid4().hex[:8]}")
    log_path = write_attempt_log(repo_path, attempt_id, {"commands_run": [command], "test_execution": result})
    failure_type = "success" if result["status"] == "success" else "test_failed"
    return make_text_result(
        {
            "status": failure_type,
            "failure_type": failure_type,
            "test_result": {
                "passed": result["status"] == "success",
                "command": command,
                "log_path": log_path,
            },
        }
    )


def tool_apply_attempt_patch(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    attempt = load_attempt(repo_path, str(arguments["attempt_id"]))
    patch_path = attempt.get("patch_path", "")
    if not patch_path or not Path(patch_path).exists():
        return make_text_result(failure_result("internal_error", "attempt patch does not exist"))
    result = git(repo_path, "apply", "--3way", patch_path, timeout_seconds=120)
    status = "success" if result["status"] == "success" else "internal_error"
    return make_text_result(
        {
            "status": status,
            "failure_type": status,
            "attempt_id": attempt.get("attempt_id"),
            "commands_run": [result["command"]],
            "changed_files": changed_files(repo_path),
            "raw": result,
        }
    )


def tool_discard_attempt(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    attempt = load_attempt(repo_path, str(arguments["attempt_id"]))
    cleanup = remove_worktree(repo_path, attempt.get("worktree_path", ""), attempt.get("branch_name"))
    attempt["discarded"] = True
    attempt["discard_cleanup"] = cleanup
    save_attempt(repo_path, attempt["attempt_id"], attempt)
    return make_text_result(
        {
            "status": "success",
            "failure_type": "success",
            "attempt_id": attempt["attempt_id"],
            "cleanup": cleanup,
        }
    )


def tool_get_git_diff(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    target_path = str(arguments.get("target_path") or repo_path)
    return make_text_result({"status": "success", "failure_type": "success", "diff": git_diff(target_path)})


def tool_inspect_changed_files(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    target_path = str(arguments.get("target_path") or repo_path)
    return make_text_result(
        {
            "status": "success",
            "failure_type": "success",
            "changed_files": changed_files(target_path),
            "diff_summary": diff_summary(target_path),
        }
    )


def tool_reset_kimi_changes(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = require_repo(str(arguments["repo_path"]))
    attempt_id = arguments.get("attempt_id")
    if not attempt_id:
        return make_text_result(
            failure_result(
                "human_confirmation_required",
                "reset_kimi_changes requires attempt_id and only cleans isolated attempts",
                confirmation_request=confirmation_request("attempt_id is required", {"repo_path": repo_path}),
            )
        )
    return tool_discard_attempt({"repo_path": repo_path, "attempt_id": attempt_id})


TOOLS: dict[str, dict[str, Any]] = {
    "create_context_pack": {
        "description": "Create or reuse a minimal context pack and stable cache key for a task.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "task_card": {"type": "object"}, "policy": {"type": "object"}},
            "required": ["repo_path"],
        },
        "handler": tool_create_context_pack,
    },
    "run_kimi_task": {
        "description": "Run Kimi Code in an isolated git worktree using a structured TASK_CARD.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_card": {"type": "object"},
                "repo_path": {"type": "string"},
                "policy": {"type": "object"},
                "attempt_id": {"type": "string"},
            },
            "required": ["task_card", "repo_path"],
        },
        "handler": tool_run_kimi_task,
    },
    "inspect_attempt": {
        "description": "Inspect a saved isolated Kimi attempt.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "attempt_id": {"type": "string"}},
            "required": ["repo_path", "attempt_id"],
        },
        "handler": tool_inspect_attempt,
    },
    "run_project_tests": {
        "description": "Run a project test command after applying command policy.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {"type": "string"},
                "test_command": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
                "task_card": {"type": "object"},
                "allowed_commands": {"type": "array"},
                "policy": {"type": "object"},
                "timeout_seconds": {"type": "integer"},
            },
            "required": ["repo_path", "test_command"],
        },
        "handler": tool_run_project_tests,
    },
    "apply_attempt_patch": {
        "description": "Apply a reviewed attempt patch to the source repository worktree.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "attempt_id": {"type": "string"}},
            "required": ["repo_path", "attempt_id"],
        },
        "handler": tool_apply_attempt_patch,
    },
    "discard_attempt": {
        "description": "Remove an isolated attempt worktree and temporary branch.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "attempt_id": {"type": "string"}},
            "required": ["repo_path", "attempt_id"],
        },
        "handler": tool_discard_attempt,
    },
    "get_git_diff": {
        "description": "Return the current git diff for a repository or attempt worktree.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "target_path": {"type": "string"}},
            "required": ["repo_path"],
        },
        "handler": tool_get_git_diff,
    },
    "inspect_changed_files": {
        "description": "Return changed files and a git diff stat for a repository or attempt worktree.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "target_path": {"type": "string"}},
            "required": ["repo_path"],
        },
        "handler": tool_inspect_changed_files,
    },
    "reset_kimi_changes": {
        "description": "Compatibility alias that only discards isolated attempts by attempt_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_path": {"type": "string"}, "attempt_id": {"type": "string"}},
            "required": ["repo_path"],
        },
        "handler": tool_reset_kimi_changes,
    },
}


def list_tools() -> list[dict[str, Any]]:
    return [{"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]} for name, spec in TOOLS.items()]


def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    method = request.get("method")
    request_id = request.get("id")
    try:
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
        elif method == "notifications/initialized":
            return None
        elif method == "tools/list":
            result = {"tools": list_tools()}
        elif method == "tools/call":
            params = request.get("params", {})
            name = params.get("name")
            arguments = params.get("arguments", {})
            if name not in TOOLS:
                raise ValueError(f"unknown tool: {name}")
            result = TOOLS[name]["handler"](arguments)
        else:
            raise ValueError(f"unknown method: {method}")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32000, "message": str(exc)}}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        response = handle_request(json.loads(line))
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
