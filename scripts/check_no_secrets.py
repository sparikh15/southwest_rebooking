"""Fail if a tracked (or about-to-be-tracked) file looks like it holds a key.

Usage: python scripts/check_no_secrets.py   (exit 1 on any finding)
Scans `git ls-files` plus untracked files that are not ignored. Never prints a matched value.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent

RULES = [
    ("JWT-style token (eyJ...)", re.compile(r"eyJ[A-Za-z0-9_-]{20,}")),
    ("OpenRouter key (sk-or-...)", re.compile(r"sk-or-[A-Za-z0-9_-]{10,}")),
    ("value set for SUPABASE_KEY or OPENROUTER_API_KEY",
     # KEY=value, or KEY = "value" (quoted); prose such as "KEY= or" is not a value
     re.compile(r"(?<![A-Za-z0-9_])(?:SUPABASE_KEY|OPENROUTER_API_KEY)[ \t]*"
                r"(?:=[^\s\"'`#,)]|=[ \t]*[\"'][^\"'\s]+[\"'])")),
    ("VITE_ variable naming a key", re.compile(r"VITE_[A-Z0-9_]*(?:KEY|SECRET|TOKEN|SUPABASE|OPENROUTER)")),
]


def scan_text(text: str) -> list[tuple[int, str]]:
    """(line number, rule name) for every hit. The matched text itself is never returned."""
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        for name, pattern in RULES:
            if pattern.search(line):
                hits.append((number, name))
    return hits


def repo_files(root: Path = ROOT) -> list[Path]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                         cwd=root, capture_output=True, check=True).stdout.decode("utf-8")
    return [root / p for p in out.split("\0") if p]


def scan_files(paths: Iterable[Path], root: Path = ROOT) -> list[tuple[str, int, str]]:
    findings = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary files (images) are skipped
        for number, name in scan_text(text):
            findings.append((str(path.relative_to(root)), number, name))
    return findings


def main() -> int:
    findings = scan_files(repo_files())
    for path, number, name in findings:
        print(f"{path}:{number}: possible secret ({name})")
    if findings:
        print("Remove the value, rotate the key, and purge it from git history.")
        return 1
    print("No secrets found in tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
