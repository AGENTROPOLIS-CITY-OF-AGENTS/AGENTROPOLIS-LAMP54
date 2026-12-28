#!/usr/bin/env python3
"""Validate the LAMP54 static showcase assets, canon tokens, and gzip budget."""
from __future__ import annotations

import gzip
import re
import sys
from pathlib import Path

REQUIRED_NONEMPTY = [
    "index.html",
    "BUILD-RECEIPT.md",
    "DESIGN.md",
    "EVIDENCE.md",
    "QUALIFICATION.md",
]
REQUIRED_PRESENT = [".nojekyll"]
PREVIEWS = [
    "previews/shadow-theatre.png",
    "previews/my-home-gym.png",
    "previews/a-day-with-margaret.png",
    "previews/dj-club.png",
]
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CANON_TOKENS = ["#080B10", "#00E5FF", "#FF2638", "#39FF7A"]
REQUIRED_LABELS = [
    "ENTITY54 GATE",
    "PRESENT SLIP",
    "LOCAL PRACTICE VERIFIED",
    "OFFICIAL SUBMISSION PENDING NEURO APPROVAL",
    "Official score UNKNOWN",
    "PRODUCTION HOLD",
]
GZIP_BUDGET_BYTES = 8192
EXTERNAL_LOAD_RE = re.compile(
    r"""(?ix)
    (?:
        \b(?:src|href|poster|data)\s*=\s*['"]\s*https?://
      | url\(\s*['"]?\s*https?://
      | @import\s+(?:url\()?['"]?\s*https?://
      | \bfetch\(\s*['"]https?://
    )
    """
)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def main() -> int:
    root = repo_root()
    failures: list[str] = []
    checks = 0

    def ok(message: str) -> None:
        nonlocal checks
        checks += 1
        print(f"OK   {message}")

    def fail(message: str) -> None:
        nonlocal checks
        checks += 1
        failures.append(message)
        print(f"FAIL {message}")

    print("LAMP54 static asset validation")
    print(f"repo: {root}")

    print("\n== required files ==")
    for rel in REQUIRED_PRESENT:
        path = root / rel
        if path.is_file():
            ok(f"{rel} present ({path.stat().st_size} bytes)")
        else:
            fail(f"{rel} missing")

    for rel in REQUIRED_NONEMPTY:
        path = root / rel
        if not path.is_file():
            fail(f"{rel} missing")
            continue
        size = path.stat().st_size
        if size <= 0:
            fail(f"{rel} is empty")
        else:
            ok(f"{rel} present ({size} bytes)")

    print("\n== preview PNGs ==")
    for rel in PREVIEWS:
        path = root / rel
        if not path.is_file():
            fail(f"{rel} missing")
            continue
        data = path.read_bytes()
        if len(data) == 0:
            fail(f"{rel} is empty")
            continue
        if not data.startswith(PNG_MAGIC):
            fail(f"{rel} does not have a valid PNG header")
            continue
        ok(f"{rel} PNG header valid ({len(data)} bytes)")

    index_path = root / "index.html"
    html = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""

    print("\n== index.html external resource loads ==")
    matches = list(EXTERNAL_LOAD_RE.finditer(html))
    raw_urls = re.findall(r"https?://[^\s\"')]+", html)
    if matches or raw_urls:
        fail(
            "index.html contains external http(s) resource loads or URLs: "
            + ", ".join(sorted(set(raw_urls)) or [m.group(0) for m in matches])
        )
    else:
        ok("zero external http:// or https:// resource loads in index.html")

    print("\n== HERMES CITY canon tokens ==")
    html_upper = html.upper()
    for token in CANON_TOKENS:
        if token.upper() in html_upper:
            ok(f"token {token} present")
        else:
            fail(f"canonical token {token} missing from index.html")

    print("\n== ENTITY54 gate and honest labels ==")
    for label in REQUIRED_LABELS:
        if label in html:
            ok(f"label present: {label}")
        else:
            fail(f"required label missing: {label}")

    if 'id="gate"' in html and 'id="app"' in html and "hidden" in html:
        ok("ENTITY54 gate markup and hidden #app present")
    else:
        fail("ENTITY54 gate / hidden #app markup missing")

    print("\n== MEOEQ gzip shell budget ==")
    raw = index_path.read_bytes() if index_path.is_file() else b""
    gz = gzip.compress(raw, compresslevel=9)
    print(f"index.html raw bytes: {len(raw)}")
    print(f"index.html gzip bytes: {len(gz)}")
    print(f"MEOEQ gzip budget: {GZIP_BUDGET_BYTES}")
    if len(gz) <= GZIP_BUDGET_BYTES:
        ok(f"gzip shell {len(gz)} <= {GZIP_BUDGET_BYTES}")
    else:
        fail(f"gzip shell {len(gz)} exceeds budget {GZIP_BUDGET_BYTES}")

    print("\n== summary ==")
    print(f"checks: {checks}")
    print(f"failures: {len(failures)}")
    if failures:
        print("RESULT FAIL")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
