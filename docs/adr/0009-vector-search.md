# ADR 0009: Vector search without sqlite-vec (proposed for phase 1)

Date: 2026-12-01 · Status: proposed

sqlite-vec has no Windows Arm64 wheel. Phase 1 will put vector search behind a
`VectorIndex` interface with a default backend that stores float32 embeddings as BLOBs in
SQLite and searches with numpy (native Arm64 wheels). One person's mail and files is roughly
100k to 1M chunks, which brute-force cosine search handles in tens of milliseconds.
sqlite-vec can be added as an optional backend if we compile it for Arm64.
Hybrid search combines this with SQLite FTS5 and re-ranks.
