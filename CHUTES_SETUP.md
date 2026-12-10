# Chutes (Subnet 64) — live inference setup + smoke test

> Status 2026-12-11: **key NOT issued yet (Park step).** Everything below
> is prepared so the key-issuing step takes ~10 minutes. No key is stored
> anywhere in this repo; never commit one.
>
> **Loop 3 update (2026-12-11): the model list is already measured — no key
> needed.** `GET https://llm.chutes.ai/v1/models` returns HTTP 200
> unauthenticated: **27 models** with USD prices
> (`ChutesProvider.list_models_public()`, tested live + unit-tested).
> Recommended first-test model: **`google/gemma-4-26B-A4B-it-TEE`**
> ($0.0433 prompt / $0.159 completion per 1M tokens as listed) — cheapest
> general chat model with a low output price. Quality A/B alternative:
> `deepseek-ai/DeepSeek-V3.2-TEE` ($1.00 / $1.00). Per-answer cost estimate
> at ~2,500 prompt + ~400 completion tokens ≈ **$0.00017** (see
> `PITCH_DECK.md` Slide 8). The key is still required to *call* a model;
> only the selection step is done.

## Key injection points (where the key lives)

| Place | What |
|---|---|
| `CHUTES_API_KEY` env var | Read by `ChutesProvider.__init__` (`app/providers.py`) and by `get_provider()` — the **only** switch that turns on live inference. Both `CHUTES_API_KEY` **and** `CHUTES_MODEL` must be set; one alone stays in demo mode. |
| `CHUTES_MODEL` env var | Model id, picked from the live `list_models()` result — never guessed. |
| `.env` file (local only) | `cp .env.example .env`, fill the two vars, restart uvicorn. `.env` is in `.gitignore` and must never be pushed. |
| `CHUTES_BASE_URL` (optional) | Default `https://llm.chutes.ai/v1`. Override only if Chutes documents a different endpoint. |

## Procedure after the key is issued (Park → agent)

1. **Park:** create a Chutes account at https://chutes.ai/app (Bittensor
   wallet signature login) → issue an API key → hand the key to the agent
   via a secure channel (never in chat history that gets pasted into a
   repo, never in a screenshot).
2. **Agent:** list callable models with the real key (no guessing):
   ```bash
   cd subnet-scout
   CHUTES_API_KEY='<key>' .venv/bin/python -c "
   from app.providers import ChutesProvider
   import os
   p = ChutesProvider(api_key=os.environ['CHUTES_API_KEY'], model='placeholder')
   print(p.list_models())"
   ```
   Note: `ChutesProvider.__init__` requires a model value to construct, so
   `'placeholder'` is used only for the `list_models()` call; the real
   model is set in step 3.
3. Pick `CHUTES_MODEL` from that list (prefer a general chat model; record
   the chosen id + price tier in `../PHASE2.md`), write both vars to `.env`,
   restart uvicorn.
4. **Verify live inference:**
   ```bash
   curl http://localhost:8000/api/health
   # expect: {"ok": true, "version": "0.3.0", "provider": "chutes-sn64"}
   curl -X POST http://localhost:8000/api/ask -H 'Content-Type: application/json' \
     -d '{"question":"Which subnets offer decentralized LLM inference?"}'
   # expect: provider "chutes-sn64", answer is a real synthesized sentence
   # (not "[DEMO SYNTHESIS ...]"), citations still live + health-ranked.
   ```
5. Record in `../PHASE2.md`: model id, `/api/ask` latency, whether the
   answer cited live data correctly. If the model hallucinates a subnet
   name/number, that is a demo-blocking finding — report it, do not hide it.
6. **Re-record the demo** (`../DEMO_SCRIPT.md`) only after step 4 passes,
   so the video shows `chutes-sn64`, not demo mode.

## Honest fallback when there is no key (current state)

- `get_provider()` returns `MockProvider` (`mock-demo`). Every answer is
  prefixed `[DEMO SYNTHESIS — set CHUTES_API_KEY for live Chutes (Subnet 64)
  inference]` and the UI shows `— via mock-demo`.
- The mock no longer echoes raw context (v0.3.0): it builds a structured
  summary — top pick by health, ranked candidates with emission snapshot
  dates, degraded warnings — from live metagraph.sh data. It is a template
  over live data, **not LLM reasoning**, and the answer says so.
- If Chutes fails mid-request, the agent falls back to the labelled demo
  provider over the same live data instead of crashing (tested:
  `test_provider_failure_falls_back_to_demo`); the provider name becomes
  `chutes-sn64-fallback-demo` so the fallback is visible, not silent.
- Key rotation: issue a new key at chutes.ai/app, replace `.env`, restart.
  Old keys must be revoked at the source; nothing in the repo references
  a specific key value.
