# ADR 0001: Windows on Arm64 findings for the proposed stack

Date: 2026-12-01 · Status: accepted

Checked against PyPI file lists and release notes on 2026-11-30.

| Component | Native win_arm64 | Decision |
|---|---|---|
| FastAPI, uvicorn, httpx, APScheduler, keyring, google-auth | pure Python | use |
| pydantic-core, numpy, psutil, pywin32, rpds-py, onnxruntime, sqlcipher3 | wheels | use |
| cryptography (needed by msal) | none since 46.0.4 | pin 46.0.3 (ADR 0002) |
| sqlite-vec | no win_arm64 wheel in any release | not used; ADR 0009 |
| ctranslate2 / faster-whisper | none | phase 3 uses whisper.cpp or onnxruntime |
| llama.cpp | CUDA Arm64 Windows build of ggml-cuda only, no server in CI | evaluate on device |
| Ollama | Arm64 Windows build exists; CUDA on N1X unconfirmed | default, verify on device |

CUDA on Windows on Arm (13.4) was a developer preview at the time of checking.
Model runtime choice is deferred to a benchmark on the Surface (ADR 0010).
