"""Fail if any production dependency lacks a native Windows Arm64 wheel (ADR 0002).

Reads uv.lock and the production dependency set (`uv export --no-dev` with the Windows
extras). Each package must ship a win_arm64 wheel or a pure-Python (none-any) wheel.
Run: uv run python scripts/check_arm64_wheels.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Spec section 2.3: packages that exist to send telemetry or crash reports never ship.
FORBIDDEN = re.compile(
    r"^(opentelemetry-(sdk|exporter.*|distro|instrumentation.*)|sentry-sdk|posthog|"
    r"segment-analytics.*|analytics-python|mixpanel|bugsnag|rollbar|datadog|ddtrace|"
    r"newrelic|honeycomb.*|logfire|fastapi-cloud-cli)$")


def production_packages() -> set[str]:
    out = subprocess.run(
        ["uv", "export", "--frozen", "--no-dev", "--no-hashes", "--no-emit-project",  # noqa: S607
         "--extra", "microsoft", "--extra", "windows", "--format", "requirements-txt"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    names = set()
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        requirement, _, marker = line.partition(";")
        # Skip packages that are never installed on Windows.
        if marker and ("sys_platform != 'win32'" in marker
                       or "platform_system != 'Windows'" in marker
                       or "sys_platform == 'darwin'" in marker
                       or "sys_platform == 'linux'" in marker):
            continue
        name = re.split(r"[=<>!~ \[]", requirement, maxsplit=1)[0]
        names.add(name.lower().replace("_", "-"))
    return names


def main() -> int:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    wanted = production_packages()
    problems = []
    telemetry = sorted(n for n in wanted if FORBIDDEN.match(n))
    for pkg in lock.get("package", []):
        name = pkg["name"].lower()
        if name not in wanted:
            continue
        wheels = [Path(w["url"]).name for w in pkg.get("wheels", [])]
        ok = any("win_arm64" in w or "none-any" in w or "py3-none-win_arm64" in w
                 for w in wheels)
        status = "ok " if ok else "MISSING"
        print(f"[{status}] {name} {pkg.get('version', '')}")
        if not ok:
            problems.append(name)
    if telemetry:
        print(f"\nTelemetry packages are forbidden (spec 2.3): {', '.join(telemetry)}",
              file=sys.stderr)
        return 1
    if problems:
        print(f"\nNo native Windows Arm64 wheel for: {', '.join(problems)}", file=sys.stderr)
        return 1
    print("\nAll production dependencies have native Windows Arm64 or pure-Python wheels.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
