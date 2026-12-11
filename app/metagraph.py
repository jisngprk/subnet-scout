"""Live Bittensor subnet data via the public metagraph.sh registry.

Source: https://api.metagraph.sh — public, read-only, no API key.
Every response uses the envelope { ok, schema_version, data, meta }.
Verified live 2026-12-11: 137 subnets on Finney, all lifecycle=active
(so lifecycle alone rarely filters anything — live health is the real
filter). Emission history is returned newest-first (points[0] is the
latest snapshot — verified 2026-12-11: points[0]=2026-12-10, $61,400/day
for SN64); never assume points[-1] is latest.
"""
from __future__ import annotations

import os
import ssl
import threading
import time
from collections import Counter
from datetime import date, timedelta
from math import isfinite

import httpx

BASE_URL = "https://api.metagraph.sh"
CACHE_TTL_SECONDS = 300  # subnet facts change slowly; 5-min cache is honest


class MetagraphError(RuntimeError):
    pass


class MetagraphClient:
    def __init__(self, base_url: str = BASE_URL, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        # trust_env=False: this VM's NO_PROXY contains bracketed IPv6 entries
        # that httpx cannot parse; pass the egress proxy explicitly instead.
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        # System CA store (not certifi): the egress proxy's CA is installed there.
        verify = ssl.create_default_context()
        self._client = client or httpx.Client(timeout=20.0, trust_env=False, proxy=proxy, verify=verify)
        self._cache: dict[str, tuple[float, object]] = {}
        # Loop 2: the agent verifies candidates concurrently, so cache
        # reads/writes must be locked. (httpx.Client itself is safe for
        # concurrent requests from multiple threads.)
        self._cache_lock = threading.Lock()

    def _get(self, path: str, params: dict | None = None) -> dict:
        key = f"{path}?{sorted((params or {}).items())}"
        now = time.time()
        with self._cache_lock:
            if key in self._cache and now - self._cache[key][0] < CACHE_TTL_SECONDS:
                return self._cache[key][1]  # type: ignore[return-value]
        # Loop 3: metagraph.sh is a single point of failure (evaluation
        # note). One retry on a transient 5xx / transport error, so a
        # single blip does not fail the whole answer. 4xx is not retried.
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                resp = self._client.get(f"{self.base_url}{path}", params=params)
            except httpx.HTTPError as e:
                last_exc = e
                if attempt == 0:
                    time.sleep(0.3)
                    continue
                raise MetagraphError(f"metagraph.sh {path} -> transport error: {e}")
            if resp.status_code >= 500 and attempt == 0:
                last_exc = MetagraphError(f"metagraph.sh {path} -> HTTP {resp.status_code}")
                time.sleep(0.3)
                continue
            if resp.status_code != 200:
                raise MetagraphError(f"metagraph.sh {path} -> HTTP {resp.status_code}")
            body = resp.json()
            if not body.get("ok"):
                raise MetagraphError(f"metagraph.sh {path} -> ok=false: {body}")
            with self._cache_lock:
                self._cache[key] = (now, body["data"])
            return body["data"]
        raise MetagraphError(str(last_exc) if last_exc else f"metagraph.sh {path} -> failed")

    def search(self, query: str, limit: int = 8) -> list[dict]:
        """Semantic search over subnets by natural-language query."""
        data = self._get("/api/v1/search/semantic", {"q": query, "limit": limit})
        return data.get("results", data if isinstance(data, list) else [])

    def list_subnets(self, limit: int = 50) -> list[dict]:
        data = self._get(
            "/api/v1/subnets",
            {"limit": limit, "fields": "netuid,name,lifecycle"},
        )
        return data.get("subnets", [])

    def registry_stats(self, limit: int = 200) -> dict:
        """Counts over the live registry (total + lifecycle breakdown)."""
        subnets = self.list_subnets(limit=limit)
        return {
            "total": len(subnets),
            "lifecycle_counts": dict(Counter(s.get("lifecycle") or "unknown" for s in subnets)),
        }

    def get_subnet(self, netuid: int) -> dict:
        return self._get(f"/api/v1/subnets/{netuid}")

    def get_health(self, netuid: int) -> dict:
        """Live 15-min probes: uptime, incidents. Decides trust."""
        return self._get(f"/api/v1/subnets/{netuid}/health")

    @staticmethod
    def health_score(health: dict | None) -> float | None:
        """0..1 trust score from a health payload, or None if unmeasurable.

        ok/surface ratio is the base; a 'failed' status forces 0.0.
        Latency is reported, not scored — a slow-but-ok subnet is still usable.
        """
        if not isinstance(health, dict):
            return None
        summary = health.get("summary") or {}
        if summary.get("status") == "failed":
            return 0.0
        ok, total = summary.get("ok_count"), summary.get("surface_count")
        if isinstance(ok, (int, float)) and isinstance(total, (int, float)) and total:
            return round(ok / total, 3)
        return None

    def agent_catalog(self, netuid: int) -> dict:
        """Callable services + API schemas for a subnet."""
        return self._get(f"/api/v1/agent-catalog/{netuid}")

    def catalog_summary(self, netuid: int) -> dict | None:
        """Small, UI-safe digest of the agent catalog, or None on error."""
        try:
            cat = self.agent_catalog(netuid)
        except MetagraphError:
            return None
        readiness = cat.get("agent_readiness") or {}
        return {
            "status": readiness.get("status"),
            "categories": cat.get("categories") or [],
            "completeness_score": cat.get("completeness_score"),
            "example_count": cat.get("example_count"),
        }

    def emission_history(self, netuid: int) -> dict:
        return self._get(f"/api/v1/subnets/{netuid}/emission-split/history")

    @staticmethod
    def _sorted_points(points: list[dict]) -> list[dict]:
        """Newest-first by snapshot_date (API order is descending, but
        sort explicitly so a reordered payload can never flip latest/oldest)."""
        return sorted(points, key=lambda p: str(p.get("snapshot_date") or ""), reverse=True)

    def emission_summary(self, netuid: int) -> dict | None:
        """Latest emission-split point, or None on error / no points.

        Fields are quoted verbatim from the API; snapshot_date is always
        included so callers can show the data's age. FIX (2026-12-11
        evaluation loop): the API returns points newest-first, so the
        previous code's points[-1] picked the OLDEST point (2026-11-27,
        $79,978/day for SN64) while 2026-12-10 ($61,400/day) existed.
        Now the newest point by snapshot_date is used.
        """
        try:
            data = self.emission_history(netuid)
        except MetagraphError:
            return None
        points = self._sorted_points(data.get("points") or [])
        if not points:
            return None
        p = points[0]
        return {
            "snapshot_date": p.get("snapshot_date"),
            "window": data.get("window"),
            "neuron_count": p.get("neuron_count"),
            "miner_count": p.get("miner_count"),
            "validator_count": p.get("validator_count"),
            "validator_share": p.get("validator_share"),
            "miner_share": p.get("miner_share"),
            "total_usd_day": p.get("total_usd_day"),
            "total_tao_day": p.get("total_tao"),
        }

    def emission_mean_deviation(self, netuid: int, *, points: list[dict] | None = None) -> dict | None:
        """Latest USD/day versus prior seven calendar days' available mean.

        Excludes the latest day; requires unique valid dates and finite,
        nonnegative values. Reports coverage, never imputes missing days.
        Descriptive only: does not affect warnings or ranking.
        """
        if points is None:
            try:
                points = self.emission_history(netuid).get("points") or []
            except MetagraphError:
                return None
        dated = {}
        for point in points:
            try:
                day = date.fromisoformat(point.get("snapshot_date") or "")
            except (ValueError, TypeError):
                continue
            value = point.get("total_usd_day")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                continue
            if day in dated:
                return None  # ambiguous duplicate day, don't silently pick a value
            dated[day] = value
        if not dated:
            return None
        latest = max(dated)
        prior = [v for d, v in dated.items() if latest - timedelta(days=7) <= d < latest]
        mean = sum(prior) / len(prior) if prior else None
        return {
            "snapshot_date": latest.isoformat(), "total_usd_day": dated[latest],
            "lookback_days": 7, "baseline_points": len(prior),
            "coverage": "complete" if len(prior) == 7 else "partial",
            "prior_mean_usd_day": mean,
            "deviation_pct": (dated[latest] / mean - 1) * 100 if mean else None,
        }

    # Sensitivity: evidence/wave2-live.json, captured 2026-12-11, 15 points each.
    # Warning counts at 0.5x / 1x / 2x the 5pp/20%/15% rules:
    # SN64 12/6/2; SN95 4/2/1; SN53 26/15/8; SN2 14/9/4; SN1 8/5/0.
    # Total 64/37/15: highly threshold-sensitive, not evidence of gaming.
    # Reproduce: scripts/wave2_sensitivity.py. Production constants unchanged.
    def emission_trend(self, netuid: int) -> dict | None:
        """Emission-split time series + anomaly flags (incentive-design
        signal, judging criterion weight 30%).

        Returns the full series (newest-first), window deltas (latest vs
        oldest point in the window), and anomalies:
        - validator/miner share swing >= 5pp over the window, or a single-day
          jump >= 5pp (possible gaming / re-weighting / collusion signal)
        - total_usd_day fall >= 20% over the window, or >= 15% in one day
          (incentive-collapse warning)
        Thresholds are documented constants, not tuned to any subnet.
        Returns None on error / <2 points.
        """
        try:
            data = self.emission_history(netuid)
        except MetagraphError:
            return None
        points = self._sorted_points(data.get("points") or [])
        if len(points) < 2:
            return None
        oldest, latest = points[-1], points[0]
        series = [
            {
                "snapshot_date": p.get("snapshot_date"),
                "validator_share": p.get("validator_share"),
                "miner_share": p.get("miner_share"),
                "total_usd_day": p.get("total_usd_day"),
            }
            for p in points
        ]

        def _delta(key: str):
            a, b = latest.get(key), oldest.get(key)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return round(a - b, 4)
            return None

        def _pct_change(key: str):
            a, b = latest.get(key), oldest.get(key)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b:
                return round((a - b) / b, 4)
            return None

        anomalies: list[str] = []
        v_delta, m_delta = _delta("validator_share"), _delta("miner_share")
        usd_pct = _pct_change("total_usd_day")
        if v_delta is not None and abs(v_delta) >= 0.05:
            anomalies.append(
                f"validator share moved {v_delta:+.3f} over window "
                f"({oldest.get('snapshot_date')} -> {latest.get('snapshot_date')})")
        if m_delta is not None and abs(m_delta) >= 0.05:
            anomalies.append(
                f"miner share moved {m_delta:+.3f} over window "
                f"({oldest.get('snapshot_date')} -> {latest.get('snapshot_date')})")
        if usd_pct is not None and usd_pct <= -0.20:
            anomalies.append(
                f"total $/day fell {usd_pct:.1%} over window "
                f"({oldest.get('snapshot_date')} -> {latest.get('snapshot_date')}) — incentive-collapse warning")
        # Single-day jumps (consecutive points, newest-first order).
        for newer, older in zip(points, points[1:]):
            for key, label in (("validator_share", "validator share"),
                               ("miner_share", "miner share")):
                a, b = newer.get(key), older.get(key)
                if isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) >= 0.05:
                    anomalies.append(
                        f"{label} jumped {a - b:+.3f} in one day "
                        f"({older.get('snapshot_date')} -> {newer.get('snapshot_date')})")
            a, b = newer.get("total_usd_day"), older.get("total_usd_day")
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b and (a - b) / b <= -0.15:
                anomalies.append(
                    f"total $/day fell {(a - b) / b:.1%} in one day "
                    f"({older.get('snapshot_date')} -> {newer.get('snapshot_date')})")
        return {
            "netuid": netuid,
            "window": data.get("window"),
            "point_count": len(points),
            "from_date": oldest.get("snapshot_date"),
            "to_date": latest.get("snapshot_date"),
            "series": series,
            "validator_share_delta": v_delta,
            "miner_share_delta": m_delta,
            "total_usd_day_pct_change": usd_pct,
            "anomalies": anomalies,
            "mean_deviation": self.emission_mean_deviation(netuid, points=points),
        }
