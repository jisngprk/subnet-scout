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
        import re

        lines = [ln.strip() for ln in user.splitlines()
                 if ln.strip().startswith("- [netuid ")]
        picks: list[str] = []
        for ln in lines:
            m = re.match(r"- \[netuid (\d+)\] ([^—]+?) — (.*?)(?: \| health=|$)", ln)
            if not m:
                picks.append(ln)
                continue
            netuid, name, subtitle = m.group(1), m.group(2).strip(), m.group(3).strip()
            health = re.search(r"health=([^(]+?)\s*\(", ln)
            score = re.search(r"\(score ([^)]+)\)", ln)
            em = re.search(r"emissions snapshot ([^:]+): validators ([^,]+), miners ([^ ]+)", ln)
            warn = "Warning: health degraded" in ln
            desc = f"[netuid {netuid}] {name}"
            if health:
                desc += f" — health {health.group(1).strip()}"
                if score:
                    desc += f" (score {score.group(1)})"
            if em:
                desc += f"; emissions snapshot {em.group(1)}: validators {em.group(2)}, miners {em.group(3)}"
            cat = re.search(r"agent-catalog: ([^,]+), completeness ([^,]+)", ln)
            if cat:
                desc += f"; catalog {cat.group(1).strip()} (completeness {cat.group(2).strip()})"
            if warn:
                desc += " — WARNING: degraded, verify before integrating"
            picks.append(desc)
        if not picks:
            return (
                "[DEMO SYNTHESIS — set CHUTES_API_KEY for live Chutes (Subnet 64) inference]\n\n"
                "No live, healthy subnet matched this question in the data provided. "
                "That is the honest answer from the live registry — do not guess a subnet."
            )
        top = picks[0]
        body = "\n".join(f"{i + 1}. {p}" for i, p in enumerate(picks))
        return (
            "[DEMO SYNTHESIS — set CHUTES_API_KEY for live Chutes (Subnet 64) inference]\n\n"
            "Top pick (healthiest verified candidate): "
            f"{top}\n\n"
            "Ranked candidates (healthiest first, from live data cited below):\n"
            f"{body}\n\n"
            "Summary: the subnets above are the live, verified candidates for this "
            "question, ranked by live health probe, not by fame. Check each citation's "
            "health status and emission snapshot date before integrating — "
            "a subnet marked deprecated/parked or with failing probes should not "
            "be used in production. This summary is a template over live data, "
            "not LLM reasoning; live Chutes inference replaces it when configured."
        )


def get_provider() -> object:
    """Chutes when configured, otherwise the labelled mock provider."""
    if os.environ.get("CHUTES_API_KEY") and os.environ.get("CHUTES_MODEL"):
        return ChutesProvider()
    return MockProvider()
