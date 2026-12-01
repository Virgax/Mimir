# Choosing models

Run `mimir inventory`. It reports total memory, GPU memory (or unified memory) and a
budget for model weights.

| Role | Job | Budget ≥ 80 GB | ≥ 40 GB | ≥ 14 GB |
|---|---|---|---|---|
| agent | planning, multi-step tool use, writing | 100B+ MoE class (e.g. gpt-oss-120b) | ~30B class | ~20B class (gpt-oss-20b) |
| fast | interactive chat | ~20-30B class | ~20B class | same as agent |
| classifier | triage, extraction | 4-9B class | 4-9B | 4B |
| embed | memory search | multilingual EN/FR/ES embedding model | same | same |

Before choosing a model, check:
- local weights exist (no cloud-only catalog entries);
- native tool calling in the runtime you use;
- licence allows this use;
- origin, if it matters for clients or audits (open question in the spec).

Then run `uv run python evals/run.py --role agent` and compare pass rates and timings on
the actual Surface. Prefer the smallest model that passes the suite.

Config example (`%LOCALAPPDATA%\Mimir\config.toml`):
```toml
[models.roles]
agent = "gpt-oss:120b"
fast = "gpt-oss:20b"
classifier = "hf.co/<user>/<repo>-GGUF:Q4_K_M"   # any GGUF on Hugging Face
embed = "bge-m3"
```
