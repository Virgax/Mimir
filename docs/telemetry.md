# Telemetry and update checks

| Component | Status |
|---|---|
| Mimir | Sends nothing. No analytics, crash reporting or update checks. |
| Python libraries | `mimir.telemetry` sets `DO_NOT_TRACK`, Hugging Face offline/telemetry flags, OpenTelemetry `OTEL_SDK_DISABLED` and exporters `none`; the installer sets them for the user too. CI forbids telemetry packages. |
| FastAPI | Depends on `opentelemetry-api` (no-op without an SDK, which is never installed). |
| uvicorn | No telemetry; server and date headers disabled. |
| Ollama | Turn off automatic updates in its settings after install. It is bound to 127.0.0.1. Cloud models are refused by `pull-models.ps1`; check the settings for any cloud option and leave it off. |
| Web UI | No external scripts, fonts or CDNs; strict Content-Security-Policy. |

Any outbound request Mimir itself makes to a host outside the allowlist fails in code.
