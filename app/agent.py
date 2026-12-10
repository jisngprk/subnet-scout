"""Subnet Scout agent v0.2: plan -> discover -> verify -> compare -> answer.

Every factual claim in the final answer must trace to a citation produced
here. Subnets that fail the health/lifecycle check are listed as rejected,
never silently dropped — that is the whole point of a *verifiable* agent.

v0.2 changes vs v0.1:
- Citations carry a health_score (ok/surface ratio) and are ranked by it,
  so the best-verified subnet is presented first, not search order.
- Health 'failed' / 0-ok subnets are rejected, not just deprecated/parked
  ones (live registry is 137/137 lifecycle=active, so health is the filter
  that actually bites). 'degraded' subnets stay cited, flagged as a warning.
- Economics are now in the context: latest emission-split point (with its
  snapshot date — the API returns points newest-first, see metagraph.py) and agent-catalog readiness
  (callable? categories? completeness?) per candidate.
- Empty questions get a guidance answer with no citations instead of a
  misleading registry dump. Provider failure falls back to the labelled
  demo provider instead of crashing the request.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .metagraph import MetagraphClient, MetagraphError
from .providers import MockProvider

SYSTEM_PROMPT = """You are Subnet Scout, a research agent for the Bittensor network.
Answer ONLY from the live subnet data provided in the user message.
Every factual claim must cite its source as [netuid N].
If the data does not support an answer, say so plainly instead of guessing.
Do not invent subnet names, prices, or performance numbers.
Emission figures carry a snapshot date — always mention it, never present
lagging economics as current. A 'degraded' health flag is a warning, not a
rejection; a 'failed' health check is."""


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

        # 2. Verify — health + lifecycle per candidate; reject dead ones.
        # 3. Compare — emission split + agent-catalog readiness per candidate.
        citations, rejected = [], []
        seen: set[int] = set()
        for c in candidates:
            netuid = c["netuid"]
            if netuid in seen:
                continue
            seen.add(netuid)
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

            cit = Citation(netuid=netuid, name=name, subtitle=subtitle,
                           lifecycle=lifecycle, health=health_note,
                           health_score=score,
                           search_score=c.get("score"),
                           emission=emission_note, catalog=catalog_note)
            if lifecycle in ("deprecated", "parked"):
                cit.note = f"Rejected: lifecycle={lifecycle}"
                rejected.append(cit)
                continue
            if score == 0.0 or status == "failed":
                cit.note = f"Rejected: health check failed — 0 surfaces ok (status={status})"
                rejected.append(cit)
                continue
            if status == "degraded":
                cit.note = "Warning: health degraded — usable, verify before integrating"
            citations.append(cit)

        # Rank: healthiest first, then search relevance. A degraded-but-real
        # subnet still outranks an unmeasurable one.
        def _rank(cit: Citation):
            hs = cit.health_score if cit.health_score is not None else -1.0
            ss = cit.search_score if isinstance(cit.search_score, (int, float)) else 0.0
            return (-hs, -ss)

        citations.sort(key=_rank)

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
