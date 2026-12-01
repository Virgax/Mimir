# ADR 0010: Models, runtime and distribution

Date: 2026-12-01 · Status: accepted

- Models are chosen per role in config. Defaults are placeholders that run on a dev PC;
  the real choice follows `mimir inventory` on the Surface and `evals/run.py` scores.
- Runtime: Ollama by default (Arm64 build exists, one-command pulls, OpenAI-compatible API).
  llama.cpp's server is the alternative if Ollama does not use the N1X GPU. Both are reached
  only through `ModelGateway` on loopback.
- Models come from Hugging Face (Ollama pulls `hf.co/<repo>:<quant>` GGUFs directly) or the
  Ollama library, during setup only (`installer/pull-models.ps1`). Cloud-only catalog
  entries are refused.
- Releases are versioned on GitHub: a tag builds `Mimir-<version>.zip` (CI workflow
  `release.yml`). Upgrading = download, extract, re-run `installer/install.ps1`. Data and
  config are kept. The app never checks for updates itself (spec 2.3, 2.4).
