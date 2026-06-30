#!/usr/bin/env python3
"""Run a project test command and mirror its output."""

from __future__ import annotations

import argparse
import subprocess


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo_path")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    result = subprocess.run(
        args.command,
        cwd=args.repo_path,
        text=True,
        capture_output=True,
        check=False,
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

