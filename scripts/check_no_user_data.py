"""Fail if tracked files contain things that look like real user data (spec section 2.5).

Looks for: email addresses outside reserved test domains, GUIDs (tenant/client ids),
JWTs and other token shapes, private keys. Optionally also checks terms listed in a local
file named by MIMIR_PRIVATE_TERMS (one per line; e.g. real names), which stays outside the repo.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_EMAIL_DOMAINS = re.compile(
    r"@([a-z0-9-]+\.)*(example\.(test|com|org|net)|test|invalid|localhost|anthropic\.com)$", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
GUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
TOKENS = re.compile(
    r"(eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"  # JWT
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|ghp_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}|ya29\.[A-Za-z0-9_-]{20,}"
    r"|1//0[A-Za-z0-9_-]{30,})")
SKIP_SUFFIXES = {".png", ".jpg", ".ico", ".lock"}
# GUIDs that are public, well-known Microsoft values are fine; list them here if needed.
ALLOWED_GUIDS: set[str] = set()


def tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,  # noqa: S607
                         check=True).stdout.decode()
    return [ROOT / p for p in out.split("\0") if p]


def main() -> int:
    private_terms: list[str] = []
    terms_file = os.environ.get("MIMIR_PRIVATE_TERMS")
    if terms_file and Path(terms_file).exists():
        private_terms = [t.strip() for t in Path(terms_file).read_text(encoding="utf-8")
                         .splitlines() if t.strip() and not t.startswith("#")]
    findings = []
    for path in tracked_files():
        if path.suffix in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(ROOT)
        for n, line in enumerate(text.splitlines(), 1):
            for email in EMAIL.findall(line):
                if not ALLOWED_EMAIL_DOMAINS.search(email):
                    findings.append(f"{rel}:{n}: email address {email}")
            for guid in GUID.findall(line):
                if guid.lower() not in ALLOWED_GUIDS:
                    findings.append(f"{rel}:{n}: GUID (tenant/client id?)")
            if TOKENS.search(line):
                findings.append(f"{rel}:{n}: token or key")
            # Private terms apply to code, tests and fixtures; the spec in docs/ names people.
            if not str(rel).startswith("docs/"):
                for term in private_terms:
                    if re.search(rf"\b{re.escape(term)}\b", line, re.I):
                        findings.append(f"{rel}:{n}: private term")
    if findings:
        print("Possible user data in the repository:\n  " + "\n  ".join(findings),
              file=sys.stderr)
        return 1
    print("No user data patterns found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
