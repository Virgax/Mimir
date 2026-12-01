"""Turn off telemetry, analytics and update pings in every dependency we know of.

Spec section 2.3: no telemetry, analytics, crash reporting or auto-update pings.
These variables are set for this process and inherited by any child process
(for example a model runtime started by the installer). The installer also sets
them machine-wide for the Mimir user (installer/install.ps1).
"""

from __future__ import annotations

import os

KILL_SWITCHES: dict[str, str] = {
    # Generic opt-out honoured by many tools.
    "DO_NOT_TRACK": "1",
    # Hugging Face libraries: never phone home, never download at runtime.
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    # Chroma / LangChain style analytics flags, in case a future dependency pulls them in.
    "ANONYMIZED_TELEMETRY": "False",
    "LANGCHAIN_TRACING_V2": "false",
    # OpenTelemetry: FastAPI depends on opentelemetry-api (a no-op without an SDK). We never
    # install the SDK or exporters (CI checks), and these switches stop one if it appears.
    "OTEL_SDK_DISABLED": "true",
    "OTEL_TRACES_EXPORTER": "none",
    "OTEL_METRICS_EXPORTER": "none",
    "OTEL_LOGS_EXPORTER": "none",
    # Python packaging tools that may run under this environment.
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
}
# Model runtimes (Ollama's desktop updater, llama.cpp) are configured by the installer,
# and the outbound allowlist blocks anything they would try regardless. See docs/telemetry.md.


def disable_all() -> None:
    """Set every kill switch, without overriding a stricter value set by the operator."""
    for key, value in KILL_SWITCHES.items():
        os.environ.setdefault(key, value)
