# CodeLens AI — Performance Test Report

**Audit Date:** 2026-12-30 | **Commit:** `53bd2ac`

## 1. Controlled Concurrency Benchmark (`GET /api/v1/agents/registry`)

| Concurrency | Avg Latency (ms) | P95 Latency (ms) | Error Rate | Total Wall Time |
| ---: | ---: | ---: | ---: | ---: |
| `10` workers | `88.10 ms` | `107.52 ms` | `0%` (`0/10`) | `0.11 s` |
| `25` workers | `94.64 ms` | `108.20 ms` | `0%` (`0/25`) | `0.12 s` |

## 2. Frontend Bundle Metrics (`vite build`)
- **Modules Transformed:** `1,744`
- **Main Entry Bundle (`index.js`):** `289.60 kB` (`83.08 kB` gzip) — zero chunk-size warnings (`React.lazy` code splitting active across 11 routes).
- **Largest Lazy Chunk (`ProjectWorkspacePage.js`):** `106.67 kB` (`27.58 kB` gzip).

## 3. Inference & Test Suite Timings
- **Ollama `/api/tags`:** `< 100 ms` (`200 OK`).
- **Ollama `/api/embeddings` (`nomic-embed-text:latest`):** Timed out at `15.0s` on cold model load (`httpcore.ReadTimeout`).
- **Full `pytest -q` (329 passed, 3 skipped):** `831.48s` (`13m 51s`).
- **Frontend `tsc + vite build + vitest` (16 tests):** `53s`.
