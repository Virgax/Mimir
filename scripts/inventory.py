"""Report this machine's hardware and a model budget. Run: uv run python scripts/inventory.py"""

from __future__ import annotations

import json
import sys

from mimir import inventory


def main() -> int:
    inv = inventory.collect()
    print(json.dumps({"inventory": inv.to_dict(), "recommendation": inventory.recommend(inv)},
                     indent=2))
    if inv.emulated:
        print("\nWARNING: Python is running under x64 emulation on an Arm64 machine. "
              "Install the native Arm64 Python (the installer does this).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
