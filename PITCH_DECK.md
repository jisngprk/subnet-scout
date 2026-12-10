# Subnet Scout — Pitch Deck (Bittensor Global Hackathon, Track 3)

> Submission artifact for the HackQuest form ("short pitch: pitch deck or GTM
> strategy summary"). All live numbers are from real metagraph.sh / Chutes
> measurements on **2026-12-11**; prices are **proposed** (labelled as such),
> not market data. No TAM is claimed — see Slide 6.

## Slide 1 — Title

**Subnet Scout — a research agent that verifies Bittensor subnets live,
before you build on them.**

- One line: ask about a subnet, get an answer cited to live on-chain data —
  not model memory.
- Track 3: Build with Bittensor Subnets · 2026 Bittensor Global Hackathon
  (HackQuest / Federation) · $17,000 total prize pool, Track 3 1st $1,500.
- Repo: `github.com/jisngprk/subnet-scout` (public, MIT) · Demo: 2:30 video
  (`DEMO_SCRIPT.md`).

## Slide 2 — Problem: subnet facts go stale in days

- Bittensor has **137 subnets** on Finney mainnet (live registry,
  2026-12-11). New subnets launch, old ones die, emissions change weekly.
- A static chatbot answers from memory. It will recommend a dead subnet
  with full confidence — and the builder only finds out after integrating.
- **Live proof (2026-12-11, not a mock):** the famous SN64 Chutes was
  `degraded` (29/34 surfaces ok) while lesser-known SN53 engy and SN95
  Actual were fully `ok`; SN2 Inference Labs had 0/1 surfaces ok and was
  rejected. "Famous = healthy" is false, and only a live check shows it.

## Slide 3 — Product: discover → verify → compare → answer

1. **Discover** — semantic search over the live registry, with a relevance
   gate (best score < 0.60 → honest "no match", never a guessed citation).
2. **Verify** — 15-min health probes per candidate, in parallel
   (cold `/api/ask` ~5.4 s, warm ~10 ms); failed subnets are listed as
   *rejected*, never silently dropped.
3. **Compare** — latest emission split (with snapshot date) + agent-catalog
   readiness per candidate; citations ranked by composite score
   (0.6·health + 0.25·incentive-stability + 0.15·catalog).
4. **Answer** — synthesis on Chutes itself (Subnet 64, decentralized
   inference); without a key, a clearly labelled demo synthesis over the
   same live data. No TAO stake, no testnet deployment needed (Track 3).

## Slide 4 — Why Bittensor (and only Bittensor)

- Subnet health, emissions, and callable-service catalogs are **public,
  queryable data** — no centralized AI API offers this. The product is
  impossible without an openly competitive subnet market.
- Inference runs **on a subnet (Chutes, SN64)** answering questions about
  subnets: the stack eats its own cooking.
- Marginal cost per answer ≈ one LLM call (Slide 8) — no chain writes, no
  TAO spent by the app.

## Slide 5 — The 30% criterion: we read incentives, not just health

Judging weights incentive-mechanism design at 30%. Track 3 builds no subnet,
so Subnet Scout answers it by **reading incentives**:

- Emission-split time series (30-day window) + anomaly detector:
  validator/miner share swings ≥5pp and $/day falls ≥20% (window) /
  ≥15% (single day) raise an `INCENTIVE ALERT` on the citation.
- **Live examples (2026-12-11):** SN64 Chutes $/day −23.5% over the window;
  SN95 Actual −34.3%. A healthy-looking subnet whose emissions are
  collapsing gets demoted in ranking (SN64: health 0.853, rank 0.662, 4th).
- Single-day share jumps are frequent in live data, so alerts are
  volatility flags to investigate — documented as such, not proof of gaming.

## Slide 6 — Who pays: people for whom a wrong subnet is expensive

| Segment | Pain | Why they pay |
|---|---|---|
| Subnet builders / integrators | Integrate a dead or degraded subnet → rebuild cost, downtime | Verified pick before integrating |
| Validators / subnet operators | Emission splits shift under them; a collapsing incentive means wasted stake/work | Alerts when the incentive story breaks |
| TAO holders / researchers | 137 subnets, no trusted shortlist | Ranked, cited comparison in one question |

- Audience proxy (measured, not projected): **137 live subnets** and
  **328+ registered hackathon participants** on the official page.
- **No TAM claim is made here.** Sizing this market honestly needs
  validator/builder counts the team has not measured; the deck does not
  invent them.

## Slide 7 — Business model (proposed pricing — assumptions, not data)

| Tier | Price (proposed) | Includes |
|---|---|---|
| Free | $0 | 20 questions/day, live citations, ranked comparison |
| Scout Pro | **$19/mo** | Unlimited questions, watchlist (10 subnets), incentive alerts by email, compare history |
| Team / Validator | **$99/mo** | Watchlist (50 subnets), API access, 5 seats, weekly incentive digest |

- Prices are a starting proposal: set to be ~100× the per-answer inference
  cost (Slide 8) while staying below one hour of a builder's time.
- Free tier is the acquisition channel: every free answer demonstrates the
  live-verification difference.

## Slide 8 — Unit economics (measured prices, stated assumptions)

- **Chutes model prices, measured live 2026-12-11** (`GET /v1/models`,
  no key needed — 27 models): recommended first-test model
  `google/gemma-4-26B-A4B-it-TEE`, **$0.0433 / $0.159** per 1M tokens
  (prompt / completion as listed). Quality alternative for A/B:
  `deepseek-ai/DeepSeek-V3.2-TEE`, $1.00 / $1.00.
- **Per-answer estimate (assumption: ~2,500 prompt + ~400 completion
  tokens):** 2,500/1M × $0.0433 + 400/1M × $0.159 ≈ **$0.00017/answer**.
  At Pro $19/mo, one subscriber covers ~110,000 answers of inference.
- **Other costs:** metagraph.sh is free/public (no key); hosting is a
  single small VPS (~$5–10/mo, assumption). No TAO, no chain fees.
- **Sustainability risk, stated:** single upstream dependency
  (metagraph.sh). Mitigations shipped: 5-min cache, one retry on transient
  5xx (Loop 3); roadmap: second data source (direct Bittensor API /
  taostats) as fallback — not built yet.

## Slide 9 — Go-to-market (30 / 60 / 90 days after submission)

- **Channels:** Bittensor Discord + X (where builders already argue about
  subnets), HackQuest community, subnet-builder communities, weekly
  "subnet health report" posts generated by the product itself (dogfooding:
  the report *is* a demo).
- **Days 0–30 (launch):** public repo + demo video live; free tier open;
  post the SN64-degraded-vs-SN53-ok finding as the launch story.
  Target (not a promise): 50 beta users.
- **Days 31–60:** Pro tier + watchlist/alerts ship; convert the most
  active free users. Target: first 10 paying subscribers.
- **Days 61–90:** Team tier + API; weekly digest as the retention loop.
  Target: first validator-team customer.
- **Community prize lever:** the $100 × 5 community awards are decided by
  platform vote — the launch story is built to be shared, not just submitted.

## Slide 10 — Roadmap, risks, ask

- **Roadmap:** mainnet-ready monitoring (alerts → API → multi-source
  fallback) → paid tiers → subnet-comparison pages per category
  (inference / storage / prediction).
- **Risks (stated, not hidden):** Chutes key not yet issued — live
  inference is unmeasured until then (demo mode is labelled, never faked);
  metagraph.sh single dependency (mitigations in Slide 8); relevance gate
  is calibrated on 5 live probes (a very niche legit query can score below
  0.60 — rephrasing is the remedy).
- **Ask:** judge the live demo, not the pitch. Run `/api/ask` on any
  subnet question and check the citations against metagraph.sh yourself —
  that check *is* the product.
