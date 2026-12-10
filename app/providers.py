"""LLM providers for synthesis. Inference is pluggable:

- ChutesProvider: Subnet 64 (Chutes), OpenAI-compatible chat completions.
  Needs CHUTES_API_KEY (Park issues at chutes.ai/app; wallet-gated).
  Default base https://llm.chutes.ai/v1 — the metagraph search result for
  Chutes lists https://llm.chutes.ai/v1/models, so this is the LLM endpoint;
  confirm model list + auth with a live key before the demo recording.
- MockProvider: deterministic, keyless. Used for demo/tests; answers are
  explicitly labelled demo synthesis so nothing is passed off as live inference.
"""
from __future__ import annotations

import os
import ssl

import httpx


class ProviderError(RuntimeError):
    pass


class ChutesProvider:
    name = "chutes-sn64"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        client: httpx.Client | None = None,
    ):
        self.api_key = api_key or os.environ.get("CHUTES_API_KEY", "")
        self.base_url = (base_url or os.environ.get("CHUTES_BASE_URL", "https://llm.chutes.ai/v1")).rstrip("/")
        self.model = model or os.environ.get("CHUTES_MODEL", "")
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        verify = ssl.create_default_context()
        self._client = client or httpx.Client(timeout=60.0, trust_env=False, proxy=proxy, verify=verify)
        if not self.api_key:
            raise ProviderError("CHUTES_API_KEY is not set")
        if not self.model:
            raise ProviderError("CHUTES_MODEL is not set (pick a model from chutes.ai)")

    def list_models(self) -> list[str]:
        """GET /v1/models — the model ids this key can actually call.

        Call this after issuing a key (Park step) to pick CHUTES_MODEL from
        reality instead of guessing. Raises ProviderError on auth failure.
        """
        resp = self._client.get(
            f"{self.base_url}/models",
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        if resp.status_code != 200:
            raise ProviderError(f"Chutes models HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json().get("data", [])
        return [m.get("id") for m in data if isinstance(m, dict) and m.get("id")]

    @classmethod
    def list_models_public(cls, base_url: str | None = None,
                           client: httpx.Client | None = None) -> list[dict]:
        """GET /v1/models with NO key — Loop 3 live finding (2026-12-11):
        Chutes serves the model catalogue unauthenticated (HTTP 200, 27
        models with USD prices). So the model shortlist + per-answer cost
        can be measured before any key exists; the key is only needed to
        actually call a model. Returns the raw model entries (id + price),
        not just ids, because the prices feed the pitch unit economics.
        """
        import os as _os
        import ssl as _ssl

        base = (base_url or _os.environ.get(
            "CHUTES_BASE_URL", "https://llm.chutes.ai/v1")).rstrip("/")
        proxy = _os.environ.get("HTTPS_PROXY") or _os.environ.get("https_proxy")
        verify = _ssl.create_default_context()
        own = client or httpx.Client(timeout=30.0, trust_env=False,
                                     proxy=proxy, verify=verify)
        resp = own.get(f"{base}/models")
        if resp.status_code != 200:
            raise ProviderError(f"Chutes models HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json().get("data", [])

    def complete(self, system: str, user: str) -> str:
        resp = self._client.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.2,
            },
        )
        if resp.status_code != 200:
            raise ProviderError(f"Chutes HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()["choices"][0]["message"]["content"]


class MockProvider:
    """Keyless demo synthesis. Never claims to be live inference.

    Unlike the v0.2 echo (which returned the context lines verbatim),
    this builds a structured summary from the live citation lines:
    top pick by health, degraded warnings, and the emission snapshot.
    It still cannot reason like an LLM — the [DEMO SYNTHESIS] label
    stays on every answer, and live Chutes inference (CHUTES_API_KEY)
    replaces it when a key is issued. See CHUTES_SETUP.md.
    """

    name = "mock-demo"

    def complete(self, system: str, user: str) -> str:
        """Human-readable summary over the live citation lines (Loop 2).

        The v0.3 output was a numbered dump of the raw context lines; this
        version reads as a short verdict + one plain-language line per
        candidate + a "check before using" line. It still cannot reason like
        an LLM — the [DEMO SYNTHESIS] label stays on every answer, and live
        Chutes inference (CHUTES_API_KEY) replaces it when a key is issued.
        See CHUTES_SETUP.md.
        """
        import re

        label = ("[DEMO SYNTHESIS — set CHUTES_API_KEY for live Chutes "
                 "(Subnet 64) inference]\n\n")

        def _share(raw: str) -> str:
            """Emission shares arrive with up to 9 decimals (0.410002288);
            show at most 3, without trailing zeros (0.505 stays 0.505)."""
            try:
                return f"{float(raw):.3f}".rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                return raw

        lines = [ln.strip() for ln in user.splitlines()
                 if ln.strip().startswith("- [netuid ")]
        parsed = []
        for ln in lines:
            m = re.match(r"- \[netuid (\d+)\] ([^—]+?) — (.*?)(?: \| health=|$)", ln)
            if not m:
                continue
            netuid, name = m.group(1), m.group(2).strip()
            hm = re.search(r"health=([^(]+?)\s*\((\d+|\?)/(\d+|\?) surfaces ok, "
                           r"avg latency ([^)]+)\)", ln)
            em = re.search(r"emissions snapshot ([^:]+): validators ([^,]+), "
                           r"miners ([^ ]+)", ln)
            usd = re.search(r"~\$([\d,]+)/day total", ln)
            cat = re.search(r"agent-catalog: ([^,]+), completeness ([^,]+)", ln)
            alert = re.search(r"INCENTIVE ALERT: (.+?)(?:\. emissions snapshot|$)", ln)
            degraded = "Warning: health degraded" in ln
            if hm:
                status = hm.group(1).strip()
                health_txt = (f"{status}, {hm.group(2)} of {hm.group(3)} surfaces ok"
                              f" (typical latency {hm.group(4)})")
            else:
                health_txt = "health check unavailable"
            desc = f"[netuid {netuid}] {name} — {health_txt}."
            if em:
                desc += (f" Validators take {_share(em.group(2))} of the emission split "
                         f"and miners {_share(em.group(3))} (snapshot {em.group(1)}).")
                if usd:
                    desc += f" Total emissions about ${usd.group(1)} per day."
            if cat:
                desc += f" Agent catalog is {cat.group(1).strip()}."
            parsed.append({"netuid": netuid, "name": name, "desc": desc,
                           "degraded": degraded,
                           # "Check before using" stays scannable: first alert
                           # per subnet only (window-level alert comes first).
                           "alert": alert.group(1).strip().split(";")[0].strip()
                           if alert else None,
                           "snapshot": em.group(1) if em else None})
        if not parsed:
            return (
                label + "No live, healthy subnet matched this question in the data "
                "provided. That is the honest answer from the live registry — "
                "do not guess a subnet."
            )
        out = label + f"Best verified pick: {parsed[0]['desc']}\n"
        if len(parsed) > 1:
            out += "\nOther verified candidates, healthiest first:\n"
            out += "\n".join(f"- {p['desc']}" for p in parsed[1:])
            out += "\n"
        checks = []
        for p in parsed:
            if p["degraded"]:
                checks.append(f"[netuid {p['netuid']}] {p['name']} is degraded — "
                              "verify before integrating")
            if p["alert"]:
                checks.append(f"[netuid {p['netuid']}] {p['name']} has an incentive "
                              f"alert: {p['alert']}")
        snapshots = sorted({p["snapshot"] for p in parsed if p["snapshot"]})
        if snapshots:
            checks.append("Emission figures are snapshots (latest "
                          f"{snapshots[-1]}) — check the latest before deciding")
        if checks:
            out += "\nCheck before using: " + "; ".join(checks) + ".\n"
        out += ("\nThis summary is a template over live data, not LLM reasoning; "
                "live Chutes inference replaces it when configured.")
        return out


def get_provider() -> object:
    """Chutes when configured, otherwise the labelled mock provider."""
    if os.environ.get("CHUTES_API_KEY") and os.environ.get("CHUTES_MODEL"):
        return ChutesProvider()
    return MockProvider()
