"""Mimir: a local, private executive assistant."""

from mimir import telemetry as _telemetry

# Kill telemetry switches before any third-party library is imported by submodules.
_telemetry.disable_all()

__version__ = "0.1.0"
