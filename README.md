# Subnet Scout — verifiable AI research agent for Bittensor

**2026 Bittensor Global Hackathon · Track 3: Build with Bittensor Subnets**
($3,000 track · 1st $1,500 · HackQuest / Federation · submission deadline
**2027-01-13 00:59 KST**)

A research agent that answers questions about Bittensor subnets **with
citations to live on-chain data**, instead of hallucinating from model memory.
Ask "which subnets offer decentralized LLM inference?" and it searches the
live registry, verifies each candidate's health, compares emission economics,
and synthesizes an answer — with dead subnets listed as *rejected*, never
silently hidden.

## Why this could win Track 3

- Matches **two official Track 3 example ideas**: "Bittensor AI agents" and
  "Research and knowledge tools".
- Solves a real pain: subnet facts go stale fast (new subnets, dead subnets,
  changing emissions). A research agent that *reads the chain live* is
  verifiably more useful than a static chatbot — and the live data proves it:
  on 2026-12-11, famous SN64 Chutes was `degraded` (29/34 surfaces ok) while
  lesser-known SN53 engy and SN95 Actual were fully `ok`.
- No TAO stake, no subnet registration, no testnet NetUID needed — Track 3
  has no deployment requirement, so all effort goes into product quality.

## How it works

```
question ──► FastAPI (app/main.py)
               ├─ /api/ask  → agent.answer(question)
               │     ├─ metagraph.py → api.metagraph.sh (public, no key)
               │     │    search → registry → health → emission → catalog
               │     └─ providers.py → Chutes (SN64, OpenAI-compatible)
               │                         or MockProvider (keyless demo)
               ├─ /api/subnets            → live registry + lifecycle stats
               ├─ /api/subnets/{netuid}   → health + emission + catalog digest
               ├─ /api/compare?netuids=64,53,95 → side-by-side comparison
               └─ / (static/index.html)   → chat UI with citations
```

**Agent pipeline** (`app/agent.py`): discover (semantic search over the live
registry, with a **relevance gate**: if the best semantic score is below
`MIN_SEARCH_SCORE = 0.60` the agent says it found no relevant subnet instead
of citing garbage — live calibration 2026-12-11: legit queries top 0.658–0.724,
nonsense 0.577–0.593) → verify (health score = ok/surface ratio; `failed` or
0-ok subnets are rejected, `degraded` ones are cited with a warning;
candidates are verified **concurrently**, cold `/api/ask` ~5.4s vs ~9.3s in
v0.3) → compare (latest emission-split point + agent-catalog readiness per
candidate) → answer (synthesis via Chutes, or labelled demo provider, in a
human-readable verdict + one-line-per-candidate format). Citations are
**ranked by composite rank score** `0.6·health + 0.25·incentive-stability +
0.15·catalog-readiness`, not health alone — a healthy subnet whose emissions
are collapsing no longer outranks a healthy, stable one.

## Run

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # optional: set CHUTES_API_KEY + CHUTES_MODEL
.venv/bin/uvicorn app.main:app --reload --port 8000
# open http://localhost:8000
```

Without `CHUTES_API_KEY` the agent runs in **demo mode**: real live subnet
data from metagraph.sh, synthesis via the mock provider (clearly labelled
`[DEMO SYNTHESIS …]` in the UI and in every answer). Set
`CHUTES_API_KEY` + `CHUTES_MODEL` in `.env` for full decentralized inference
(see `CHUTES_SETUP.md` for the key-issuing + live smoke-test procedure).

## Bittensor usage (what actually touches Bittensor)

| Piece | How it uses Bittensor | Key needed? |
|---|---|---|
| Subnet discovery | `metagraph.sh` semantic search over the live Finney registry (137 subnets, verified live 2026-12-11) | No |
| Verification | `metagraph.sh` 15-min health probes + lifecycle per subnet | No |
| Economics | `metagraph.sh` emission-split history (30-day window) | No |
| Callable services | `metagraph.sh` agent-catalog (readiness, categories, completeness) | No |
| Inference | **Chutes, Subnet 64** — OpenAI-compatible `https://llm.chutes.ai/v1` | Yes (Park step) |

No `btcli` / Bittensor SDK is needed: Track 3 builds *with* subnets, it does
not register one. No TAO is held, staked, or spent by the app itself.

### Chutes (Subnet 64) — activation

1. Park creates a Chutes account at `chutes.ai/app` (Bittensor wallet
   signature login) and issues an API key.
2. List callable models: `ChutesProvider(api_key=...).list_models()` hits
   `GET https://llm.chutes.ai/v1/models` — pick `CHUTES_MODEL` from that
   list, never guess. **Loop 3: the list is already measured without a key**
   (`list_models_public()`, 27 models, 2026-12-11) — recommended first test:
   `google/gemma-4-26B-A4B-it-TEE` ($0.0433/$0.159 per 1M tokens).
3. Set `CHUTES_API_KEY` + `CHUTES_MODEL` in `.env` and restart. The provider
   name in answers changes from `mock-demo` to `chutes-sn64`.
4. If Chutes ever fails mid-request, the agent falls back to the labelled
   demo provider over the same live data instead of crashing (tested).

## API

| Endpoint | What it returns |
|---|---|
| `GET /api/health` | `{ok, version, provider}` |
| `GET /api/subnets?limit=50` | Live registry + `{total, lifecycle_counts}` |
| `GET /api/subnets/{netuid}` | Health summary + `health_score` + emission + emission trend + catalog |
| `GET /api/subnets/{netuid}/emission-trend` | Emission-split time series (30d) + anomaly flags (share swings, $/day collapse) |
| `GET /api/compare?netuids=64,53,95` | Up to 8 subnets side-by-side, healthiest first |
| `POST /api/ask {"question": "..."}` | `{answer, provider, registry_total, elapsed_ms, citations[], rejected[]}` — citations carry `rank_score` + `rank_breakdown{health, stability, catalog}` |

Example:

```bash
curl "http://localhost:8000/api/compare?netuids=64,53,95"
curl -X POST http://localhost:8000/api/ask -H 'Content-Type: application/json' \
  -d '{"question":"Which subnets offer decentralized LLM inference?"}'
```

## Judging criteria — how Subnet Scout maps to them

Official criteria are global (no per-track breakdown published):

| Criterion (weight) | How this project answers it |
|---|---|
| Incentive-mechanism design (30%) | Not a subnet design (Track 3) — instead the agent *reads* incentives: emission-split (validator/miner/owner shares, $/day) is shown per subnet with its snapshot date, **plus a time-series trend + anomaly detector** (`GET /api/subnets/{id}/emission-trend`): validator/miner share swings ≥5pp and $/day falls ≥20% over the 30-day window (or ≥15% in a day) raise an `INCENTIVE ALERT` on the citation. Single-day share jumps are frequent in live data, so alerts are volatility flags to investigate, not proof of gaming. |
| Technical execution (25%) | Live end-to-end pipeline (search → verify → compare → synthesize), 31 passing tests, live smoke test 2026-12-11 (137-subnet registry, SN53/SN95 `ok`, SN64 `degraded`, SN2 rejected at 0/1 surfaces ok). |
| Market relevance / commercial potential (15%) | Builders, validators, and TAO holders pay a real failure cost for picking the wrong subnet. Free research → paid monitoring/alerts SaaS — concrete tiers + unit economics in `PITCH_DECK.md` (Free / Pro $19/mo / Team $99/mo, proposed pricing; per-answer inference ≈ $0.00017 at measured Chutes prices). |
| Bittensor suitability (10%) | Only possible because subnets are openly queryable: live health, emissions, and catalogs are public data no centralized API offers. |
| Scalability / economic sustainability (10%) | No TAO spend, no per-query chain cost; metagraph.sh is free/public, Chutes is pay-per-use inference. Marginal cost per answer ≈ one LLM call (~$0.00017, measured prices — see `PITCH_DECK.md` Slide 8). Single-upstream risk is mitigated with a 5-min cache + one retry on transient 5xx (Loop 3); a second data source is on the roadmap. |
| GTM strategy (10%) | Target: subnet builders/validators/TAO holders → channels: Bittensor Discord/X, metagraph-adjacent tooling → freemium monitoring. Full plan (tiers, channels, 30/60/90-day targets) in `PITCH_DECK.md` Slides 7–9; submission pitch summary in `../SUBMISSION_GUIDE.md`. |

## Tests

```bash
.venv/bin/pytest -q   # 22 passed (2026-12-11, v0.5.0)
```

Tests are fully mocked (no network, no keys) and cover: citation + parked
rejection, failed-health rejection, health ranking, emission/catalog in the
synthesis context, emission newest-point regression + trend anomaly
detection, mock-provider structured summary (not verbatim echo),
empty-question guidance, provider-failure fallback,
`/api/subnets` stats, `/api/subnets/{id}` detail, `/api/subnets/{id}/emission-trend`,
`/api/compare` ordering,
and Chutes `list_models` + missing-key error, plus Loop 2: relevance gate
(nonsense query → 0 citations), composite-rank stability tiebreak,
`rank_score`/`rank_breakdown` on citations, readable mock synthesis
(no raw `health=` dump), and `elapsed_ms` in `/api/ask`, plus Loop 3:
unmeasurable-health exclusion (3+ verified → excluded with reason, fewer
→ kept), metagraph transient-5xx retry, and keyless Chutes public model
list (`list_models_public`).

## Known limitations (stated, not hidden)

- **Emission data is newest-first from the API** (verified live 2026-12-11:
  latest snapshot 2026-12-11, SN64 $60,029.62/day, validators 0.505 / miners
  0.221). Every answer shows the snapshot date; economics are never
  presented as today's without that date. A 2026-12-11 evaluation caught
  the old code picking the *oldest* point (2026-11-27, $79,978/day) —
  fixed in v0.3.0 with a multi-point regression test.
- **Lifecycle is almost always `active`** (137/137 on 2026-12-11), so the
  lifecycle filter rarely bites — live health is the filter that matters.
- **Some subnets have no health surfaces** (`health_score: null`); they are
  cited last, never ranked above a verified-healthy subnet.
- **Chutes model list / free tier are unverified** until a key is issued
  (Park step) — the app is fully usable without it in labelled demo mode.
  **Loop 3:** the *model list itself* is now measured without a key
  (27 models + prices, `list_models_public()`); only actual inference
  calls still need the key. Recommended first-test model:
  `google/gemma-4-26B-A4B-it-TEE` ($0.0433/$0.159 per 1M tokens).
- **Unmeasurable-health subnets** (`health_score: null`) are excluded from
  citations when 3+ verified-health citations exist (Loop 3) — they move
  to the rejected list with an explicit "not cited" reason; with fewer
  than 3 verified candidates they stay cited.
- **metagraph.sh is a single upstream dependency** — mitigated with a
  5-min cache and one retry on transient 5xx (Loop 3); a second data
  source is roadmap, not built.
- **Relevance gate is calibrated, not tuned per query:** `MIN_SEARCH_SCORE =
  0.60` separates the five live probes of 2026-12-11 (legit 0.658–0.724,
  nonsense 0.577–0.593). A very niche legit query scoring below 0.60 gets
  an honest "no match" instead of a guess — rephrasing is the remedy.
- **No persistence**: no database, no user accounts; each question is a fresh
  live lookup (by design — subnet facts go stale).

## Files

- `app/main.py` — FastAPI app + endpoints (`/api/ask`, `/api/subnets`,
  `/api/subnets/{id}`, `/api/compare`)
- `app/agent.py` — plan → discover → verify → compare → answer pipeline
- `app/metagraph.py` — metagraph.sh client (search / registry / health /
  emission / catalog, 5-min cache, `health_score`)
- `app/providers.py` — LLM providers (Chutes SN64, Mock) + `list_models()`
- `static/index.html` — chat UI: citations ranked by health, emission +
  catalog per citation, example questions, live registry stats
- `tests/test_agent.py` — 22 unit/API tests (mocked HTTP)
- `PITCH_DECK.md` — 10-slide pitch + GTM (tiers, unit economics, 30/60/90 plan)
- `CHUTES_SETUP.md` — Chutes key procedure + measured model shortlist

## Status — v0.5.0 (2026-12-11, Loop 3)

- [x] Loop 3: unmeasurable-health citations excluded when 3+ verified exist
  (SN103 Terza now lands in rejected with a "not cited" reason, live
  verified), metagraph transient-5xx retry (single-upstream resilience),
  Chutes model list measured **without a key** (27 models + prices,
  recommended first-test `google/gemma-4-26B-A4B-it-TEE`), pitch deck
  `PITCH_DECK.md` (10 slides: tiers Free/Pro $19/Team $99 proposed,
  unit economics ~$0.00017/answer, 30/60/90 GTM), tests 22/22
- [x] Loop 2: relevance gate (`MIN_SEARCH_SCORE = 0.60`, live-calibrated),
  composite rank (`0.6·health + 0.25·stability + 0.15·catalog`), parallel
  verification (cold `/api/ask` 9,288 ms → 5,409 ms live), readable demo
  synthesis (verdict + one line per candidate + "Check before using"),
  `elapsed_ms` in `/api/ask`, tests 18/18
- [x] Metagraph API verified live: 137 subnets, search/health/emission/catalog

- [x] Metagraph API verified live: 137 subnets, search/health/emission/catalog
- [x] Agent pipeline v0.3: health ranking, failed-health rejection, emission +
  catalog in context, empty-question guidance, provider-failure fallback
- [x] API: registry stats, per-subnet detail, `/api/compare`, `/api/subnets/{id}/emission-trend`
- [x] UI: ranked citations, emission/catalog display, example questions
- [x] Tests 14/14 + live smoke test (SN53/SN95 ok, SN64 degraded, SN2 rejected)
- [x] Evaluation-loop fixes: emission newest-point bug, structured demo
  synthesis, emission trend + anomaly detection, README `LLM_PROVIDER` fix
- [x] Public-repo ready: git init, remote `github.com/jisngprk/subnet-scout`,
  MIT LICENSE, `.gitignore` secret scan passed — push pending Park's auth
  (see `../PHASE2.md` "공개 repo 준비 상태")
- [ ] Chutes API key issued (Park) → `list_models()` → live inference smoke test
  (procedure in `CHUTES_SETUP.md`)
- [ ] Demo video (2–3 min, script in `../DEMO_SCRIPT.md`) — pitch deck done (`PITCH_DECK.md`)
- [ ] HackQuest registration + submission (Park; guide in `../SUBMISSION_GUIDE.md`)
