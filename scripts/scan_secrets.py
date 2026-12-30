#!/usr/bin/env python3
"""Fail-closed repository secret scan using only the Python standard library."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".html",
    ".css",
    ".js",
    ".py",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".env",
    ".nojekyll",
    "",
}

# Split literals so this scanner does not match its own source.
PEM_MARKERS = (
    "-----BEGIN " + "PRIVATE KEY-----",
    "-----BEGIN " + "RSA PRIVATE KEY-----",
    "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
    "-----BEGIN " + "EC PRIVATE KEY-----",
    "-----BEGIN " + "DSA PRIVATE KEY-----",
)
NAMED_KEYS = (
    "OPENROUTER" + "_API_KEY",
    "PAI_DEEPSEEK" + "_API_KEY",
)
TOKEN_PATTERNS = [
    ("github-pat", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b")),
    ("github-oauth", re.compile(r"\bgho_[A-Za-z0-9]{20,}\b")),
    ("github-app", re.compile(r"\b(ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github-fine-grained", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("stripe-live", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}\b")),
    ("stripe-test", re.compile(r"\b[sr]k_test_[A-Za-z0-9]{16,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("aws-temp-key", re.compile(r"\bASIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b")),
]
ACCESS_KEY_RE = re.compile(r"[?&]k=([A-Za-z0-9_\-]{8,})")
ASSIGNMENT_RE = re.compile(
    r"""(?ix)
    \b(
        api[_-]?key
      | secret(?:[_-]?key)?
      | password
      | passwd
      | token
      | access[_-]?key
      | private[_-]?key
    )\b
    \s*[:=]\s*
    ['"]([^'"]{8,})['"]
    """
)
NAMED_ASSIGN_RE = re.compile(
    r"\b(" + "|".join(re.escape(name) for name in NAMED_KEYS) + r")\b\s*[:=]\s*['\"]?([^\s'\"]{8,})"
)
PLACEHOLDER_VALUES = {
    "changeme",
    "example",
    "placeholder",
    "your-key-here",
    "xxxxxxxx",
    "********",
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def is_env_file(path: Path) -> bool:
    name = path.name
    return name == ".env" or name.startswith(".env.")


def looks_text(path: Path) -> bool:
    if path.suffix.lower() in TEXT_SUFFIXES or path.name in {".nojekyll", ".gitignore"}:
        return True
    try:
        chunk = path.read_bytes()[:2048]
    except OSError:
        return False
    if b"\0" in chunk:
        return False
    return True


def iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        for filename in filenames:
            yield Path(dirpath) / filename


def scan_text(rel: str, text: str, findings: list[str]) -> None:
    for marker in PEM_MARKERS:
        if marker in text:
            findings.append(f"{rel}: private key material ({marker.strip('-')})")
    for name, pattern in TOKEN_PATTERNS:
        for match in pattern.finditer(text):
            findings.append(f"{rel}: {name} token pattern ({match.group(0)[:8]}...)")
    for match in ACCESS_KEY_RE.finditer(text):
        findings.append(f"{rel}: ?k= access key ({match.group(1)[:4]}...)")
    for match in NAMED_ASSIGN_RE.finditer(text):
        value = match.group(2)
        if value.lower() not in PLACEHOLDER_VALUES:
            findings.append(f"{rel}: assigned value for {match.group(1)}")
    for match in ASSIGNMENT_RE.finditer(text):
        value = match.group(2)
        if value.lower() in PLACEHOLDER_VALUES:
            continue
        findings.append(f"{rel}: {match.group(1)} assignment")


def main() -> int:
    root = repo_root()
    findings: list[str] = []
    scanned = 0
    env_files = 0

    print("LAMP54 fail-closed secret scan")
    print(f"repo: {root}")

    try:
        files = list(iter_files(root))
    except OSError as exc:
        print(f"FAIL: unable to walk repository: {exc}")
        return 1

    for path in files:
        rel = path.relative_to(root).as_posix()
        if is_env_file(path):
            env_files += 1
            findings.append(f"{rel}: .env file present")
            continue
        if path.suffix.lower() in {".pem", ".p12", ".pfx", ".key"}:
            findings.append(f"{rel}: credential file extension")
            continue
        if not looks_text(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                text = path.read_text(encoding="latin-1")
            except OSError as exc:
                print(f"FAIL: unable to read {rel}: {exc}")
                return 1
        except OSError as exc:
            print(f"FAIL: unable to read {rel}: {exc}")
            return 1
        scanned += 1
        scan_text(rel, text, findings)

    print(f"text files scanned: {scanned}")
    print(f".env files found: {env_files}")
    print(f"findings: {len(findings)}")
    if findings:
        print("RESULT FAIL")
        for item in findings:
            print(f"  - {item}")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
