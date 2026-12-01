# ADR 0002: Dependency policy for Windows on Arm64

Date: 2026-12-01 · Status: accepted

Every production dependency must ship a native `win_arm64` wheel or be pure Python, so
nothing builds from source on the Surface and nothing runs under x64 emulation.

- `scripts/check_dependencies.py` enforces this in CI from `uv.lock`, and also fails on
  telemetry packages (OpenTelemetry SDK/exporters, Sentry, PostHog, ...).
- `cryptography` is pinned to 46.0.3, the last release with win_arm64 wheels. msal allows
  newer versions, which would fall back to a source build. Revisit on each upgrade.
- The installer refuses to continue if Python would run emulated (`sysconfig.get_platform()`
  must be `win-arm64` on Arm64 hardware).
- FastAPI depends on `opentelemetry-api`. The API alone is a no-op and sends nothing; the
  SDK and exporters are forbidden, and `OTEL_SDK_DISABLED=true` is set.
