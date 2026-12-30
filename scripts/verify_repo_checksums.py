#!/usr/bin/env python3
"""Verify git-tracked SHA256SUMS.txt entries and lock the four room builds.

Untracked local-only manifest rows (starter .bak files and logs/) are logged
and do not fail the check when absent. Present untracked rows are hashed.
"""
from __future__ import annotations

import argparse
import hashlib
import py_compile
import subprocess
import sys
from pathlib import Path

ROOM_LOCKS = {
    "rooms/shadow-theatre/main.py": "c13ac91e561e6fd1a609870f20fa1681e274f7819a52838625e338b1cda3c3a4",
    "rooms/my-home-gym/main.py": "5be0369bdab381f2121e8e2a407584dedc1531fe95619650e4d5fd04327dc142",
    "rooms/a-day-with-margaret/main.py": "6e421d212adb81cf3be43aafa17409057f4e8543c0f10f86a3abd669f9136d91",
    "rooms/dj-club/main.py": "f425ed272b17ad6f61855c61af5d2c52aa2905a9693712aadc0c7d309c4e9ec6",
}

COMPILE_TARGETS = [
    "rooms/shadow-theatre/main.py",
    "rooms/my-home-gym/main.py",
    "rooms/a-day-with-margaret/main.py",
    "rooms/dj-club/main.py",
    "tools/check_margaret_replays.py",
]

EXPECTED_LOCAL_ONLY = [
    "rooms/shadow-theatre/main.py.starter.bak",
    "rooms/my-home-gym/main.py.starter.bak",
    "rooms/a-day-with-margaret/main.py.starter.bak",
    "rooms/dj-club/main.py.starter.bak",
    "logs/shadow-theatre-final.log",
    "logs/my-home-gym-final.log",
    "logs/a-day-with-margaret-final.log",
    "logs/dj-club-final.log",
    "logs/margaret-rubric-check.txt",
]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_tracked(root: Path) -> set[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    names = result.stdout.decode("utf-8").split("\0")
    return {name for name in names if name}


def parse_manifest(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            raise ValueError(f"{path}:{lineno}: malformed manifest line: {raw!r}")
        digest, rel = parts[0].lower(), parts[-1]
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ValueError(f"{path}:{lineno}: invalid SHA-256 digest: {digest}")
        entries.append((digest, rel))
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="SHA256SUMS.txt")
    args = parser.parse_args()

    root = repo_root()
    manifest_path = (root / args.manifest).resolve()
    failures: list[str] = []
    tracked_ok = 0
    local_only_logged = 0

    print(f"LAMP54 checksum integrity")
    print(f"repo: {root}")
    print(f"manifest: {manifest_path.relative_to(root) if manifest_path.is_relative_to(root) else manifest_path}")

    if not manifest_path.is_file():
        print(f"FAIL: manifest missing: {args.manifest}")
        return 1

    try:
        entries = parse_manifest(manifest_path)
        tracked = git_tracked(root)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"FAIL: {exc}")
        return 1

    manifest_map = {rel: digest for digest, rel in entries}
    print(f"manifest entries: {len(entries)}")
    print(f"git-tracked files: {len(tracked)}")

    print("\n== git-tracked manifest entries ==")
    for digest, rel in entries:
        if rel not in tracked:
            continue
        path = root / rel
        if not path.is_file():
            failures.append(f"tracked file missing: {rel}")
            print(f"FAIL missing tracked file {rel}")
            continue
        actual = sha256_file(path)
        if actual != digest:
            failures.append(f"hash mismatch: {rel}")
            print(f"FAIL {rel}")
            print(f"  expected {digest}")
            print(f"  actual   {actual}")
            continue
        tracked_ok += 1
        print(f"OK   {rel}  {actual}")

    print("\n== four room build SHA-256 lock ==")
    for rel, expected in ROOM_LOCKS.items():
        path = root / rel
        if rel not in tracked:
            failures.append(f"room build is not git-tracked: {rel}")
            print(f"FAIL not tracked {rel}")
            continue
        if not path.is_file():
            failures.append(f"room build missing: {rel}")
            print(f"FAIL missing {rel}")
            continue
        actual = sha256_file(path)
        manifest_digest = manifest_map.get(rel)
        if actual != expected:
            failures.append(f"room lock mismatch: {rel}")
            print(f"FAIL lock {rel}")
            print(f"  expected {expected}")
            print(f"  actual   {actual}")
            continue
        if manifest_digest != expected:
            failures.append(f"manifest does not lock {rel} to the expected digest")
            print(f"FAIL manifest lock {rel}")
            continue
        print(f"LOCK {rel}  {actual}")

    print("\n== local-only untracked manifest entries ==")
    seen_local = []
    for digest, rel in entries:
        if rel in tracked:
            continue
        seen_local.append(rel)
        path = root / rel
        local_only_logged += 1
        if path.is_file():
            actual = sha256_file(path)
            status = "present-hash-ok" if actual == digest else "present-hash-MISMATCH"
            if actual != digest:
                failures.append(f"present local-only hash mismatch: {rel}")
            print(f"LOCAL {rel}  {status}  manifest={digest}")
        else:
            print(f"LOCAL {rel}  absent (local-only; not a repo failure)  manifest={digest}")

    missing_expected = [rel for rel in EXPECTED_LOCAL_ONLY if rel not in seen_local]
    extra_local = [rel for rel in seen_local if rel not in EXPECTED_LOCAL_ONLY]
    if missing_expected:
        failures.append("expected local-only manifest entries missing from SHA256SUMS.txt")
        for rel in missing_expected:
            print(f"FAIL expected local-only entry not listed: {rel}")
    if extra_local:
        print("NOTE extra untracked manifest entries:")
        for rel in extra_local:
            print(f"  {rel}")
    print(f"local-only entries logged: {local_only_logged}")
    if local_only_logged != 9:
        failures.append(f"expected 9 local-only manifest entries, found {local_only_logged}")

    print("\n== py_compile ==")
    for rel in COMPILE_TARGETS:
        path = root / rel
        if not path.is_file():
            failures.append(f"compile target missing: {rel}")
            print(f"FAIL missing {rel}")
            continue
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            failures.append(f"py_compile failed: {rel}")
            print(f"FAIL py_compile {rel}: {exc}")
            continue
        print(f"OK   py_compile {rel}")

    print("\n== summary ==")
    print(f"tracked manifest hashes verified: {tracked_ok}")
    print(f"room locks verified: {len(ROOM_LOCKS)}")
    print(f"local-only entries logged: {local_only_logged}")
    print(f"compile targets: {len(COMPILE_TARGETS)}")
    if failures:
        print(f"RESULT FAIL ({len(failures)} issue(s))")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
