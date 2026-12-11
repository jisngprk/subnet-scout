"""Unit tests for Subnet Scout v0.2. No network, no keys: HTTP is stubbed."""
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import ScoutAgent  # noqa: E402
from app.main import app  # noqa: E402
from app.metagraph import MetagraphClient  # noqa: E402
from app.providers import ChutesProvider, MockProvider, ProviderError  # noqa: E402


@pytest.fixture(autouse=True)
def disable_live_warmup(monkeypatch):
    monkeypatch.setenv("SCOUT_WARMUP", "0")


def _stub_client():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/search/semantic":
            # Loop 2 relevance gate: nonsense queries get compressed low
            # scores (live: "zzzzqqqq" tops at 0.593), legit queries score
            # 0.658+. The stub mirrors that split.
            if "zzzz" in (request.url.params.get("q") or ""):
                scores = [0.59, 0.58, 0.57, 0.56]
            else:
                scores = [0.5, 0.9, 0.4, 0.8]
            return httpx.Response(200, json={
                "ok": True, "schema_version": 1,
                "data": {"results": [
                    {"netuid": 1, "name": "Apex", "score": scores[0]},
                    {"netuid": 64, "name": "Chutes", "score": scores[1]},
                    {"netuid": 999, "name": "DeadSubnet", "score": scores[2]},
                    {"netuid": 2, "name": "BrokenSubnet", "score": scores[3]},
                ]},
            })
        if path == "/api/v1/subnets":
            return httpx.Response(200, json={"ok": True, "schema_version": 1,
                                             "data": {"subnets": [
                                                 {"netuid": 1, "name": "Apex", "lifecycle": "active"},
                                                 {"netuid": 64, "name": "Chutes", "lifecycle": "active"},
                                                 {"netuid": 999, "name": "DeadSubnet", "lifecycle": "parked"},
                                                 {"netuid": 2, "name": "BrokenSubnet", "lifecycle": "active"},
                                             ]}})
        if path.endswith("/emission-split/history"):
            # Deliberately newest-first, 3 points: the regression trap is
            # picking points[-1] (2026-11-27, $79,978) instead of the
            # latest point (2026-12-10, $61,480).
            return httpx.Response(200, json={"ok": True, "schema_version": 1,
                                             "data": {"window": "30d", "netuid": 64, "points": [
                                                 {"snapshot_date": "2026-12-10", "neuron_count": 255,
                                                  "miner_count": 233, "validator_count": 22,
                                                  "validator_share": 0.505, "miner_share": 0.221,
                                                  "total_usd_day": 61480.0, "total_tao": 410.89},
                                                 {"snapshot_date": "2026-12-09", "neuron_count": 255,
                                                  "miner_count": 234, "validator_count": 21,
                                                  "validator_share": 0.486, "miner_share": 0.240,
                                                  "total_usd_day": 62354.0, "total_tao": 412.79},
                                                 {"snapshot_date": "2026-11-27", "neuron_count": 255,
                                                  "miner_count": 238, "validator_count": 17,
                                                  "validator_share": 0.536, "miner_share": 0.193,
                                                  "total_usd_day": 79978.25, "total_tao": 429.58}]}})
        if path.startswith("/api/v1/agent-catalog/"):
            return httpx.Response(200, json={"ok": True, "schema_version": 1,
                                             "data": {"agent_readiness": {"status": "callable"},
                                                      "categories": ["inference", "llm-serving"],
                                                      "completeness_score": 100, "example_count": 1}})
        if path.endswith("/health"):
            # netuid 1 is half-healthy, 64 fully healthy, 2 fully failed.
            netuid = int(path.split("/")[-2])
            if netuid == 2:
                summary = {"status": "failed", "surface_count": 1, "ok_count": 0, "avg_latency_ms": None}
            elif netuid == 1:
                summary = {"status": "degraded", "surface_count": 10, "ok_count": 5, "avg_latency_ms": 300}
            else:
                summary = {"status": "healthy", "surface_count": 10, "ok_count": 10, "avg_latency_ms": 120}
            return httpx.Response(200, json={"ok": True, "schema_version": 1,
                                             "data": {"summary": summary}})
        if path.startswith("/api/v1/subnets/"):
            return httpx.Response(200, json={"ok": True, "schema_version": 1,
                                             "data": {"netuid": 1, "name": "Apex"}})
        return httpx.Response(404, json={"ok": False})

    return MetagraphClient(client=httpx.Client(transport=httpx.MockTransport(handler)))


def _agent():
    return ScoutAgent(metagraph=_stub_client(), provider=MockProvider())


def test_agent_cites_live_and_rejects_parked():
    ans = _agent().answer("Which subnets offer LLM inference?")
    cited = {c.netuid for c in ans.citations}
    assert cited == {1, 64}, cited
    assert [c.netuid for c in ans.rejected] == [999, 2]
    assert "DEMO SYNTHESIS" in ans.text
    assert ans.provider == "mock-demo"


def test_api_ask_end_to_end():
    import app.main as main_mod

    main_mod._agent = _agent()
    with TestClient(app) as client:
        r = client.post("/api/ask", json={"question": "LLM inference subnets?"})
        assert r.status_code == 200
        body = r.json()
        assert len(body["citations"]) == 2
        assert len(body["rejected"]) == 2
        assert body["provider"] == "mock-demo"
        assert body["registry_total"] == 4


def test_mock_provider_labels_demo():
    text = MockProvider().complete("sys", "user")
    assert "DEMO SYNTHESIS" in text


def test_empty_question_returns_guidance_no_citations():
    ans = _agent().answer("   ")
    assert ans.citations == [] and ans.rejected == []
    assert "Ask me about" in ans.text


def test_citations_ranked_by_health_not_search_order():
    # Netuid 64 has the higher search score AND the better health; netuid 1
    # is degraded (5/10). Healthiest must come first.
    ans = _agent().answer("LLM inference?")
    assert [c.netuid for c in ans.citations] == [64, 1]
    assert ans.citations[0].health_score == 1.0
    assert ans.citations[1].health_score == 0.5
    assert "degraded" in ans.citations[1].note.lower()


def test_failed_health_rejected_not_cited():
    ans = _agent().answer("LLM inference?")
    rejected = {c.netuid: c.note for c in ans.rejected}
    assert 2 in rejected and "failed" in rejected[2]
    assert 2 not in {c.netuid for c in ans.citations}


def test_emission_and_catalog_in_context():
    ans = _agent().answer("Compare inference subnets by health and emissions")
    # Mock provider echoes the context, so the synthesis must carry both.
    assert "2026-12-10" in ans.text  # LATEST emission snapshot, not the oldest
    assert "callable" in ans.text
    assert "0.505" in ans.text  # validator share from the LATEST stub point
    assert "79978" not in ans.text  # oldest point's $/day must not leak in


def test_emission_summary_picks_newest_not_oldest():
    """Regression test for the 2026-12-11 evaluation defect: API returns
    points newest-first, so points[-1] was the OLDEST point."""
    client = _stub_client()
    em = client.emission_summary(64)
    assert em["snapshot_date"] == "2026-12-10"
    assert em["validator_share"] == 0.505
    assert em["total_usd_day"] == 61480.0


def test_emission_trend_detects_usd_collapse():
    client = _stub_client()
    trend = client.emission_trend(64)
    assert trend is not None
    assert trend["to_date"] == "2026-12-10" and trend["from_date"] == "2026-11-27"
    assert trend["point_count"] == 3
    assert trend["total_usd_day_pct_change"] == pytest.approx(-0.231, abs=0.001)
    assert any("fell" in a and "$/day" in a for a in trend["anomalies"])


def test_mock_provider_summarizes_not_echoes():
    ans = _agent().answer("Which subnets offer LLM inference?")
    assert "Best verified pick" in ans.text
    assert "[netuid 64]" in ans.text
    # The old mock returned the raw context verbatim; the new one must not.
    assert "Based on the live subnet data cited below" not in ans.text
    assert "Registry: 4 subnets" not in ans.text
    # Loop 2 readability: no raw data-dump fragments in the answer text.
    assert "health=" not in ans.text
    assert "(score " not in ans.text
    assert "Check before using" in ans.text
    assert MetagraphClient.health_score({"summary": {"status": "healthy", "ok_count": 5, "surface_count": 10}}) == 0.5
    assert MetagraphClient.health_score({"summary": {"status": "failed", "ok_count": 0, "surface_count": 1}}) == 0.0
    assert MetagraphClient.health_score({}) is None
    assert MetagraphClient.health_score(None) is None


def test_nonsense_question_returns_no_citations():
    """Loop 2 relevance gate (evaluation defect 3): a nonsense query whose
    best semantic score is below MIN_SEARCH_SCORE gets an honest 'no match'
    answer, not confident citations."""
    ans = _agent().answer("zzzzqqqq nonexistent thing")
    assert ans.citations == [] and ans.rejected == []
    assert "couldn't find" in ans.text
    assert ans.registry_total == 4


def test_composite_rank_stability_breaks_health_tie():
    """Loop 2 second signal: equal health -> the incentive-stable subnet
    ranks first; equal everything -> search score breaks the tie."""
    from app.agent import catalog_score, composite_rank, stability_score

    assert stability_score(None) == 0.5  # no data is neutral, not a penalty
    assert stability_score({"anomalies": []}) == 1.0
    assert stability_score({"anomalies": ["a"]}) == 0.6
    assert stability_score({"anomalies": ["a", "b"]}) == 0.3
    assert stability_score({"anomalies": ["a", "b", "c"]}) == 0.0
    assert catalog_score(None) == 0.5
    assert catalog_score({"completeness_score": 100}) == 1.0
    assert catalog_score({"completeness_score": 50}) == 0.5
    stable = composite_rank(1.0, 1.0, 1.0)
    collapsing = composite_rank(1.0, 0.0, 1.0)
    assert stable == 1.0 and collapsing == 0.75
    assert stable > collapsing
    # Unmeasurable health counts as 0, never outranks a fully healthy subnet
    # even with perfect stability/catalog (0.4 < 0.6).
    assert composite_rank(None, 1.0, 1.0) == 0.4
    assert composite_rank(None, 1.0, 1.0) < composite_rank(1.0, 0.0, 0.0)


def test_citations_carry_rank_score():
    ans = _agent().answer("LLM inference?")
    assert [c.netuid for c in ans.citations] == [64, 1]
    for c in ans.citations:
        assert c.rank_score is not None
        assert set(c.rank_breakdown) == {"health", "stability", "catalog"}
        assert c.rank_breakdown["health"] == c.health_score
    # Stub trend has 3 anomalies for every subnet, catalog 100 for both,
    # so the health gap still decides: 64 (1.0) beats 1 (0.5).
    assert ans.citations[0].rank_score > ans.citations[1].rank_score


def test_ask_response_includes_elapsed_ms():
    import app.main as main_mod

    main_mod._agent = _agent()
    with TestClient(app) as client:
        r = client.post("/api/ask", json={"question": "LLM inference subnets?"})
        assert r.status_code == 200
        assert isinstance(r.json()["elapsed_ms"], int)
        assert r.json()["elapsed_ms"] >= 0


def test_provider_failure_falls_back_to_demo():
    class Boom:
        name = "chutes-sn64"

        def complete(self, system, user):
            raise ProviderError("Chutes HTTP 503")

    ans = ScoutAgent(metagraph=_stub_client(), provider=Boom()).answer("LLM inference?")
    assert ans.provider == "chutes-sn64-fallback-demo"
    assert "DEMO SYNTHESIS" in ans.text
    assert len(ans.citations) == 2  # live data still cited despite inference outage


def test_subnets_endpoint_returns_stats():
    import app.main as main_mod

    orig = main_mod.MetagraphClient
    main_mod.MetagraphClient = lambda *a, **k: _stub_client()
    try:
        with TestClient(app) as client:
            r = client.get("/api/subnets")
        assert r.status_code == 200
        assert r.json()["stats"] == {"total": 4, "lifecycle_counts": {"active": 3, "parked": 1}}
    finally:
        main_mod.MetagraphClient = orig


def test_subnet_detail_and_compare_endpoints():
    import app.main as main_mod

    orig = main_mod.MetagraphClient
    main_mod.MetagraphClient = lambda *a, **k: _stub_client()
    try:
        with TestClient(app) as client:
            d = client.get("/api/subnets/64")
            assert d.status_code == 200
            assert d.json()["health_score"] == 1.0
            assert d.json()["emission"]["snapshot_date"] == "2026-12-10"
            assert d.json()["emission_trend"]["to_date"] == "2026-12-10"
            assert d.json()["emission_trend"]["anomalies"]
            assert d.json()["catalog"]["status"] == "callable"
            t = client.get("/api/subnets/64/emission-trend")
            assert t.status_code == 200
            assert t.json()["point_count"] == 3
            assert t.json()["series"][0]["snapshot_date"] == "2026-12-10"
            c = client.get("/api/compare?netuids=1,64,2")
            assert c.status_code == 200
            rows = c.json()["compared"]
            assert [r["netuid"] for r in rows] == [64, 1, 2]  # healthiest first
            assert rows[2]["health_status"] == "failed"
    finally:
        main_mod.MetagraphClient = orig


def test_chutes_list_models_and_missing_key():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer key-123"
        return httpx.Response(200, json={"data": [{"id": "model-a"}, {"id": "model-b"}]})

    p = ChutesProvider(api_key="key-123", model="model-a",
                       client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.list_models() == ["model-a", "model-b"]
    with pytest.raises(ProviderError):
        ChutesProvider(api_key="", model="model-a")


# ---- Loop 3 tests ----

class _FakeMeta:
    """Duck-typed metagraph stub for the Loop 3 unmeasurable-health rule.

    health_map: netuid -> health_score value, or None for 'no surfaces
    probed' (health_score None)."""

    def __init__(self, health_map):
        self.health_map = health_map

    def search(self, q, limit=8):
        return [{"netuid": n, "name": f"S{n}", "score": 0.8}
                for n in self.health_map]

    def registry_stats(self, limit=200):
        n = len(self.health_map)
        return {"total": n, "lifecycle_counts": {"active": n}}

    def list_subnets(self, limit=200):
        return [{"netuid": n, "name": f"S{n}", "lifecycle": "active"}
                for n in self.health_map]

    def get_health(self, netuid):
        s = self.health_map[netuid]
        if s is None:
            return {"summary": {}}
        return {"summary": {"status": "healthy" if s == 1.0 else "degraded",
                            "surface_count": 10, "ok_count": int(s * 10),
                            "avg_latency_ms": 100}}

    def emission_trend(self, netuid):
        return None

    def emission_summary(self, netuid):
        return None

    def catalog_summary(self, netuid):
        return None


def test_unmeasurable_health_excluded_when_three_verified():
    """Loop 3 (evaluation note): SN103-style unmeasurable subnet is dropped
    from citations when 3+ verified-health candidates exist — but recorded
    in rejected with the reason, never silently hidden."""
    ans = ScoutAgent(metagraph=_FakeMeta({64: 1.0, 53: 1.0, 95: 1.0, 103: None}),
                     provider=MockProvider()).answer("LLM inference?")
    assert {c.netuid for c in ans.citations} == {64, 53, 95}
    excluded = {c.netuid: c.note for c in ans.rejected}
    assert 103 in excluded and "Not cited" in excluded[103]
    assert "unmeasurable" in excluded[103]


def test_unmeasurable_health_kept_when_few_verified():
    """Same rule, other side: with only 1 verified candidate the
    unmeasurable subnet stays cited — a niche query must not lose its
    only matches."""
    ans = ScoutAgent(metagraph=_FakeMeta({64: 1.0, 103: None}),
                     provider=MockProvider()).answer("LLM inference?")
    assert {c.netuid for c in ans.citations} == {64, 103}
    assert ans.rejected == []


def test_metagraph_retries_transient_500():
    """Loop 3 resilience: one retry on a transient 5xx from metagraph.sh
    (single point of failure); a 4xx is still raised at once."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(500, json={"ok": False})
        return httpx.Response(200, json={"ok": True, "schema_version": 1,
                                         "data": {"subnets": [
                                             {"netuid": 0, "name": "root",
                                              "lifecycle": "active"}]}})

    client = MetagraphClient(client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.list_subnets(limit=1)[0]["netuid"] == 0
    assert calls["n"] == 2


def test_chutes_public_model_list_needs_no_key():
    """Loop 3 live finding: Chutes serves /v1/models unauthenticated, so
    the model shortlist + prices can be measured before any key exists.
    No Authorization header must be sent."""
    def handler(request: httpx.Request) -> httpx.Response:
        assert "Authorization" not in request.headers
        return httpx.Response(200, json={"data": [
            {"id": "google/gemma-4-26B-A4B-it-TEE",
             "price": {"input": {"usd": 0.0433}, "output": {"usd": 0.159}}}]})

    models = ChutesProvider.list_models_public(
        client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert models[0]["id"] == "google/gemma-4-26B-A4B-it-TEE"
    assert models[0]["price"]["input"]["usd"] == 0.0433


def _history_client(points):
    return MetagraphClient(client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={
            "ok": True, "data": {"window": "30d", "points": points}}))))


def test_emission_reversed_payload():
    points = _stub_client().emission_history(64)["points"]
    normal, reversed_client = _history_client(points), _history_client(points[::-1])
    assert normal.emission_summary(64) == reversed_client.emission_summary(64)
    assert normal.emission_trend(64) == reversed_client.emission_trend(64)
    assert reversed_client.emission_summary(64)["total_usd_day"] == 61480


def test_emission_empty_points():
    client = _history_client([])
    assert client.emission_summary(64) is None
    assert client.emission_trend(64) is None


def test_emission_single_point():
    client = _history_client([{"snapshot_date": "2026-12-10", "total_usd_day": 12}])
    assert client.emission_summary(64)["total_usd_day"] == 12
    assert client.emission_trend(64) is None


def test_emission_missing_snapshot_dates():
    client = _history_client([{"total_usd_day": 12}, {"total_usd_day": 10}])
    assert client.emission_summary(64)["snapshot_date"] is None
    trend = client.emission_trend(64)
    assert trend["to_date"] is None and trend["from_date"] is None
    assert trend["point_count"] == 2
    assert all(p["snapshot_date"] is None for p in trend["series"])
    mixed = _history_client([{"total_usd_day": 99},
                             {"snapshot_date": "2026-12-10", "total_usd_day": 12}])
    assert mixed.emission_summary(64)["total_usd_day"] == 12


def test_mean_deviation_calendar_window_and_order():
    points = [{"snapshot_date": f"2026-12-{day:02d}", "total_usd_day": 100}
              for day in range(3, 10)]
    points += [{"snapshot_date": "2026-12-10", "total_usd_day": 80},
               {"snapshot_date": "2026-12-02", "total_usd_day": 10000}]
    client = _history_client(points)
    result = client.emission_mean_deviation(64)
    assert result['baseline_points'] == 7 and result['coverage'] == 'complete'
    assert result['prior_mean_usd_day'] == 100
    assert result['deviation_pct'] == pytest.approx(-20)
    assert _history_client(points[::-1]).emission_mean_deviation(64) == result
    assert client.emission_trend(64)['mean_deviation'] == result
    assert client.emission_trend(64)['anomalies']  # rule behavior retained


def test_mean_deviation_empty_invalid_single_and_zero():
    assert _history_client([]).emission_mean_deviation(64) is None
    assert _history_client([{'total_usd_day': 10}]).emission_mean_deviation(64) is None
    client = _history_client([{'snapshot_date': '2026-12-10', 'total_usd_day': 10}])
    assert client.emission_mean_deviation(64)['deviation_pct'] is None
    result = _history_client([{'snapshot_date': '2026-12-10', 'total_usd_day': 10},
                              {'snapshot_date': '2026-12-09', 'total_usd_day': 0}]).emission_mean_deviation(64)
    assert result['prior_mean_usd_day'] == 0 and result['deviation_pct'] is None


def test_mean_deviation_gaps_invalid_and_duplicates():
    points = [{'snapshot_date': '2026-12-10', 'total_usd_day': 120},
              {'snapshot_date': '2026-12-05', 'total_usd_day': 100},
              {'snapshot_date': 'bad', 'total_usd_day': 900},
              {'snapshot_date': '2026-12-09', 'total_usd_day': float('inf')}]
    client = _history_client([])
    result = client.emission_mean_deviation(64, points=points)
    assert result['baseline_points'] == 1 and result['coverage'] == 'partial'
    assert result['deviation_pct'] == pytest.approx(20)
    assert client.emission_mean_deviation(64, points=points + [points[0]]) is None


def test_startup_warmup_populates_shared_cache(monkeypatch):
    import app.main as main
    stub = _agent()
    monkeypatch.setattr(main, '_agent', stub)
    monkeypatch.setenv('SCOUT_WARMUP', '1')
    with TestClient(app) as client:
        assert any('/64/emission-split/history' in key for key in stub.metagraph._cache)
        assert client.post('/api/ask', json={'question': main.WARMUP_QUERY}).status_code == 200


def test_startup_warmup_discovery_failure_is_nonfatal(monkeypatch):
    import app.main as main
    from app.metagraph import MetagraphError
    stub = _agent()
    def fail(*args, **kwargs):
        raise MetagraphError('offline')
    monkeypatch.setattr(stub.metagraph, 'search', fail)
    monkeypatch.setattr(main, '_agent', stub)
    monkeypatch.setenv('SCOUT_WARMUP', '1')
    with TestClient(app) as client:
        assert client.get('/api/health').status_code == 200
