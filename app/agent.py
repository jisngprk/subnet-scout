"""Subnet Scout agent v0.2: plan -> discover -> verify -> compare -> answer.

Every factual claim in the final answer must trace to a citation produced
here. Subnets that fail the health/lifecycle check are listed as rejected,
never silently dropped — that is the whole point of a *verifiable* agent.

v0.3 changes vs v0.2:
- Emission newest-point fix, structured demo synthesis, emission trend +
  INCENTIVE ALERT (see PHASE2.md "EVALUATION LOOP").

v0.4 changes vs v0.3 (Loop 2):
- Relevance gate: semantic-search scores are compressed (live calibration
  2026-12-11: legit queries top 0.658-0.724, nonsense 0.577-0.593), so
  candidates below MIN_SEARCH_SCORE (0.60) are not cited at all — the agent
  says plainly it found no relevant subnet instead of confidently citing
  garbage matches (evaluation defect 3).
- Composite ranking: citations are ranked by rank_score =
  0.6*health + 0.25*incentive-stability + 0.15*catalog-readiness, not health
  alone — a healthy subnet whose emissions are collapsing no longer
  outranks a healthy, stable one.
- Parallel verification: candidates are verified concurrently
  (ThreadPoolExecutor), cutting cold /api/ask from ~9.3s (v0.3) to ~3-5s.
v0.5 changes vs v0.4 (Loop 3):
- Unmeasurable-health citations are excluded when 3+ verified-health
  citations exist (evaluation note: SN103 Terza cited with no probes);
  they move to `rejected` with an explicit "not cited" reason, never
  silently dropped. With fewer than 3 verified candidates they stay.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .metagraph import MetagraphClient, MetagraphError
from .providers import MockProvider

# Live calibration 2026-12-11 (metagraph.sh semantic search, top score):
# legit "LLM inference" 0.724, "storage/compute" 0.658, "staking TAO" 0.704;
# nonsense "zzzzqqqq nonexistent thing" 0.593, "hello" 0.577. 0.60 separates
# the two groups; scores below it mean the search found no real match.
MIN_SEARCH_SCORE = 0.60

SYSTEM_PROMPT = """You are Subnet Scout, a research agent for the Bittensor network.
Answer ONLY from the live subnet data provided in the user message.
Every factual claim must cite its source as [netuid N].
If the data does not support an answer, say so plainly instead of guessing.
Do not invent subnet names, prices, or performance numbers.
Emission figures carry a snapshot date — always mention it, never present
lagging economics as current. A 'degraded' health flag is a warning, not a
rejection; a 'failed' health check is.
Format the answer for a human reader, not as a data dump: start with a
one-sentence verdict naming the best verified pick and why; then one short
line per ranked candidate in plain language (health in words, what it does,
emission split in plain terms); end with a 'Check before using' line for
degraded health or incentive alerts. Never paste the raw context lines."""


@dataclass
class Citation:
    netuid: int
    name: str
    subtitle: str = ""
    lifecycle: str | None = None
    health: str | None = None
    health_score: float | None = None
    search_score: float | None = None
    emission: str = ""
    catalog: str = ""
    note: str = ""
    # Loop 2 composite rank: 0.6*health + 0.25*stability + 0.15*catalog.
    rank_score: float | None = None
    rank_breakdown: dict = field(default_factory=dict)


def stability_score(trend: dict | None) -> float:
    """0..1 incentive-stability signal from an emission trend.

    No anomalies -> 1.0; each anomaly (share swing / $/day collapse) lowers
    it; no trend data -> 0.5 neutral (missing data must not punish a subnet).
    """
    if not trend:
        return 0.5
    n = len(trend.get("anomalies") or [])
    return {0: 1.0, 1: 0.6, 2: 0.3}.get(n, 0.0)


def catalog_score(catalog: dict | None) -> float:
    """0..1 catalog-readiness signal from completeness_score (0..100).

    Unknown catalog -> 0.5 neutral.
    """
    if not catalog:
        return 0.5
    comp = catalog.get("completeness_score")
    if isinstance(comp, (int, float)):
        return round(max(0.0, min(1.0, comp / 100.0)), 3)
    return 0.5


def composite_rank(health_score: float | None, stability: float, catalog: float) -> float:
    """Second-signal ranking: health is the base, incentive stability and
    catalog readiness break ties and demote collapsing subnets.

    Unmeasurable health counts as 0 — a subnet with no probes must not
    outrank a verified-healthy one.
    """
    h = health_score if isinstance(health_score, (int, float)) else 0.0
    return round(0.6 * h + 0.25 * stability + 0.15 * catalog, 3)


@dataclass
class Answer:
    text: str
    citations: list[Citation] = field(default_factory=list)
    rejected: list[Citation] = field(default_factory=list)
    provider: str = "mock-demo"
    registry_total: int | None = None


class ScoutAgent:
    def __init__(self, metagraph: MetagraphClient | None = None, provider=None):
        self.metagraph = metagraph or MetagraphClient()
        self.provider = provider or MockProvider()

    def _verify_candidate(self, c: dict, lifecycle_map: dict[int, str | None]
                          ) -> tuple[Citation, bool]:
        """Verify one candidate: health + lifecycle, emission + catalog.

        Returns (citation, is_rejected). Thread-safe: only reads shared
        state through MetagraphClient (cache is locked) and touches no
        mutable agent state, so ThreadPoolExecutor can run it concurrently.
        """
        netuid = c["netuid"]
        name = c.get("name") or c.get("title") or f"subnet-{netuid}"
        subtitle = c.get("subtitle", "")
        lifecycle = lifecycle_map.get(netuid) or c.get("lifecycle")
        try:
            health = self.metagraph.get_health(netuid)
            summary = health.get("summary", {}) if isinstance(health, dict) else {}
            latency = summary.get("avg_latency_ms")
            status = summary.get("status", "unknown")
            health_note = (
                f"{status} "
                f"({summary.get('ok_count', '?')}/{summary.get('surface_count', '?')} surfaces ok, "
                f"avg latency {f'{latency}ms' if latency is not None else 'n/a'})"
                if summary and summary.get("surface_count") else
                f"{status} (no surfaces probed)"
                if summary else "health check unavailable"
            )
            score = MetagraphClient.health_score(health)
        except MetagraphError:
            health_note, score, status = "health check unavailable", None, "unknown"

        emission_note, catalog_note = "", ""
        trend = self.metagraph.emission_trend(netuid)
        if trend and trend.get("anomalies"):
            anomalies = trend["anomalies"]
            shown = anomalies[:3]
            extra = f"; +{len(anomalies) - 3} more — see /api/subnets/{netuid}/emission-trend" if len(anomalies) > 3 else ""
            emission_note = "INCENTIVE ALERT: " + "; ".join(shown) + extra + ". "
        em = self.metagraph.emission_summary(netuid)
        if em:
            emission_note += (
                f"emissions snapshot {em.get('snapshot_date')}: "
                f"validators {em.get('validator_share')}, miners {em.get('miner_share')} "
                f"of split; {em.get('neuron_count')} neurons, "
                f"~${em.get('total_usd_day'):,.0f}/day total" if isinstance(em.get("total_usd_day"), (int, float))
                else f"emissions snapshot {em.get('snapshot_date')}: "
                     f"validators {em.get('validator_share')}, miners {em.get('miner_share')}"
            )
        cat = self.metagraph.catalog_summary(netuid)
        if cat:
            cats = ", ".join((cat.get("categories") or [])[:4])
            catalog_note = (
                f"agent-catalog: {cat.get('status') or 'unknown'}, "
                f"completeness {cat.get('completeness_score')}, "
                f"categories: {cats or 'none listed'}"
            )

        # Loop 2 second signal: incentive stability + catalog readiness.
        stab = stability_score(trend)
        cat_s = catalog_score(cat)
        rank = composite_rank(score, stab, cat_s)
        cit = Citation(netuid=netuid, name=name, subtitle=subtitle,
                       lifecycle=lifecycle, health=health_note,
                       health_score=score,
                       search_score=c.get("score"),
                       emission=emission_note, catalog=catalog_note,
                       rank_score=rank,
                       rank_breakdown={"health": score, "stability": stab,
                                       "catalog": cat_s})
        if lifecycle in ("deprecated", "parked"):
            cit.note = f"Rejected: lifecycle={lifecycle}"
            return cit, True
        if score == 0.0 or status == "failed":
            cit.note = f"Rejected: health check failed — 0 surfaces ok (status={status})"
            return cit, True
        if status == "degraded":
            cit.note = "Warning: health degraded — usable, verify before integrating"
        return cit, False

    def answer(self, question: str) -> Answer:
        question = (question or "").strip()
        if not question:
            return Answer(
                text="Ask me about Bittensor subnets — e.g. 'Which subnets offer "
                     "decentralized LLM inference?' or 'Compare inference subnets by "
                     "health and emissions.' I answer from live metagraph.sh data, "
                     "so I need a question to search for.",
                provider=getattr(self.provider, "name", "unknown"),
            )

        # 1. Discover — semantic search over the live registry.
        try:
            results = self.metagraph.search(question, limit=8)
        except MetagraphError:
            results = []
        candidates: list[dict] = []
        for r in results:
            netuid = r.get("netuid")
            if isinstance(netuid, int):
                r = dict(r)
                r.setdefault("name", r.get("title") or f"subnet-{netuid}")
                candidates.append(r)
        # Loop 2 relevance gate (evaluation defect 3): semantic-search scores
        # are compressed, so a nonsense query still returns ~0.59 "matches".
        # If the best scored candidate is below MIN_SEARCH_SCORE, say plainly
        # that nothing relevant was found instead of citing garbage with
        # confidence. The registry fallback below only applies when search
        # returned nothing at all (index miss / error), not to low scores.
        scored = [c for c in candidates
                  if isinstance(c.get("score"), (int, float))]
        if scored and max(c["score"] for c in scored) < MIN_SEARCH_SCORE:
            try:
                registry_total = self.metagraph.registry_stats(limit=200)["total"]
            except MetagraphError:
                registry_total = None
            return Answer(
                text="I couldn't find a Bittensor subnet that closely matches "
                     f"'{question}' in the live registry — the closest semantic "
                     "matches scored below the relevance threshold, so citing "
                     "them would be guessing. Try rephrasing with what the "
                     "subnet should do (e.g. 'LLM inference', 'decentralized "
                     "storage', 'price prediction').",
                provider=getattr(self.provider, "name", "unknown"),
                registry_total=registry_total,
            )
        if not candidates:  # search index empty/miss -> fall back to registry list
            try:
                candidates = [
                    {"netuid": s["netuid"], "name": s.get("name", ""), "search_score": None}
                    for s in self.metagraph.list_subnets(limit=20)
                    if isinstance(s.get("netuid"), int)
                ][:8]
            except MetagraphError:
                candidates = []

        # Registry size + lifecycle map (get_subnet returns surfaces, not
        # lifecycle; lifecycle comes from the registry list). Cached 5 min.
        lifecycle_map: dict[int, str | None] = {}
        registry_total: int | None = None
        try:
            stats = self.metagraph.registry_stats(limit=200)
            registry_total = stats["total"]
            for s in self.metagraph.list_subnets(limit=200):
                if isinstance(s.get("netuid"), int):
                    lifecycle_map[s["netuid"]] = s.get("lifecycle")
        except MetagraphError:
            pass

        # 2. Verify + 3. Compare, in parallel (Loop 2): each candidate needs
        # health + emission + trend + catalog calls, which were sequential
        # before (~9.3s cold). Candidates are independent, so verify them
        # concurrently; the shared 5-min cache keeps repeat calls cheap.
        unique: list[dict] = []
        seen: set[int] = set()
        for c in candidates:
            if c["netuid"] not in seen:
                seen.add(c["netuid"])
                unique.append(c)
        with ThreadPoolExecutor(max_workers=8) as pool:
            verified = list(pool.map(
                lambda c: self._verify_candidate(c, lifecycle_map), unique))
        citations, rejected = [], []
        for cit, is_rejected in verified:
            (rejected if is_rejected else citations).append(cit)

        # Rank by composite rank_score (health + incentive stability +
        # catalog readiness), then search relevance. A degraded-but-real
        # subnet still outranks an unmeasurable one.
        citations.sort(key=lambda cit: (
            -(cit.rank_score if cit.rank_score is not None else 0.0),
            -(cit.search_score if isinstance(cit.search_score, (int, float)) else 0.0),
        ))

        # Loop 3: unmeasurable-health citations (health_score None — no
        # surfaces probed, e.g. SN103 Terza). The evaluation noted such a
        # subnet still gets cited, last, which muddies the demo. When at
        # least 3 verified-health citations exist, drop the unmeasurable
        # ones from the cited list and record them as excluded (with the
        # reason) in `rejected` so nothing is silently hidden. With fewer
        # than 3 verified candidates they stay cited — a niche query must
        # not lose its only matches.
        verified = [c for c in citations if c.health_score is not None]
        if len(verified) >= 3:
            for cit in citations:
                if cit.health_score is None:
                    cit.note = ("Not cited: health unmeasurable (no surfaces "
                                "probed) — excluded only because 3+ verified "
                                "candidates exist")
                    rejected.append(cit)
            citations = verified

        context_lines = []
        if registry_total:
            context_lines.append(f"Registry: {registry_total} subnets on Finney mainnet (live list).")
        for cit in citations:
            line = (f"- [netuid {cit.netuid}] {cit.name} — {cit.subtitle} | "
                    f"health={cit.health} (score {cit.health_score})")
            if cit.emission:
                line += f" | {cit.emission}"
            if cit.catalog:
                line += f" | {cit.catalog}"
            if cit.note:
                line += f" | {cit.note}"
            context_lines.append(line)
        if not context_lines:
            context_lines.append("(No live, healthy subnet matched this question.)")

        # 4. Synthesize via decentralized inference (or labelled demo provider).
        user_msg = (
            f"Question: {question}\n\nLive subnet data (verified just now):\n"
            + "\n".join(context_lines)
        )
        try:
            text = self.provider.complete(SYSTEM_PROMPT, user_msg)
            provider_name = getattr(self.provider, "name", "unknown")
        except Exception:
            # Never fail the request because inference is down: fall back to
            # the labelled demo synthesis over the same live data.
            text = MockProvider().complete(SYSTEM_PROMPT, user_msg)
            provider_name = getattr(self.provider, "name", "unknown") + "-fallback-demo"
        return Answer(
            text=text,
            citations=citations,
            rejected=rejected,
            provider=provider_name,
            registry_total=registry_total,
        )
