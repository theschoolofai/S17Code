"""The window ledger has to be fed by the objects that actually run.

`tests/test_autonomy_governor.py` proves both ceilings, but its doubles return
`spend_usd` on a run result and `metered_calls` on a model reply. Neither key
exists on the objects a deployment wires up:

* `AgentRuntime.run` reports its ledger under `budget` (a `RunBudget.snapshot`);
* `GatewayClient.complete` — the callable `events/routes.py` passes as the
  triage gate — reports token counts and no cost at all.

So both money ceilings were being charged $0 forever. These tests use doubles
shaped like the real thing, which is the only way the gap is visible.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from s17code.events import AutonomousEventEngine, EventEnvelope, EventStore, Subscription, morning_report
from s17code.gateway import GatewayClient

# config/pricing.yaml: gemini-3.1-flash is $0.50/M in, $3.00/M out.
# 900 in + 120 out therefore prices at exactly $0.00081 per triage call.
TRIAGE_COST = 900 * 0.50 / 1_000_000 + 120 * 3.00 / 1_000_000


def _event(index: int) -> EventEnvelope:
    return EventEnvelope(id=f"e{index}", source="deployments", type="deployment.completed",
                         occurred_at=datetime.now(UTC), data={"error_rate": 6.4})


def _subscription(**changes) -> Subscription:
    body = {"id": "watch", "instruction": "Assess material error-rate increases.",
            "event_types": ["deployment.completed"], "sources": ["deployments"],
            "tenant_id": "course", "allowed_side_effects": []}
    body.update(changes)
    return Subscription(**body)


class RuntimeShapedLikeAgentRuntime:
    """Returns the keys `AgentRuntime.run` returns, and only those.

    The spend is under `budget`, exactly as `RunBudget.snapshot()` writes it.
    There is no top-level `spend_usd`; there never has been.
    """

    def __init__(self, spend: float) -> None:
        self.runs: list[str] = []
        self.spend = spend

    async def run(self, *, prompt: str, **_: object) -> dict[str, object]:
        self.runs.append(prompt)
        return {"run_id": f"run-{len(self.runs)}", "status": "completed", "answer": "done",
                "provider": "gemini", "model": "gemini-3.1-flash", "graph": {}, "trace": {},
                "events": [], "principal": "course", "economics": None, "allocations": [],
                "budget": {"total": 1.0, "spent": self.spend, "remaining": 1.0 - self.spend,
                           "calls": 1, "charges": []}}


def _real_gateway_triage_llm(calls: list[str]):
    """The genuine `GatewayClient.complete`, over a mocked gateway.

    This is the callable `events/routes.py` hands the engine, so whatever it
    omits is what the ledger really has to work with.
    """
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={
            "text": json.dumps({"relevant": True, "reason": "error rate rose",
                                "goal": "Assess the increase."}),
            "provider": "gemini", "model": "gemini-3.1-flash",
            "input_tokens": 900, "output_tokens": 120, "latency_ms": 40,
        })

    client = GatewayClient("http://gateway.test",
                           client=httpx.AsyncClient(transport=httpx.MockTransport(handle)))

    async def llm(prompt: str, system: str) -> dict[str, object]:
        return await client.complete(prompt, system)

    return llm


async def test_a_real_run_result_charges_the_daily_budget(tmp_path) -> None:
    """A run that spent money must reach the window, or daily_budget is decorative."""
    store = EventStore(tmp_path)
    runtime = RuntimeShapedLikeAgentRuntime(spend=0.004)
    engine = AutonomousEventEngine(store, runtime)
    store.put_subscription(_subscription(budget=0.01, daily_budget=0.01))
    llm = _real_gateway_triage_llm([])

    for index in range(6):
        await engine.process(_event(index), llm=llm)

    day = datetime.now(UTC).date().isoformat()
    # Three runs at $0.004 exhaust a $0.01 window; the fourth is refused.
    assert len(runtime.runs) == 3
    assert store.window_spend("watch", day, kind="run") == pytest.approx(0.012)
    assert any(item["control"] == "daily_budget" for item in store.refusals())


async def test_a_real_gateway_reply_charges_the_triage_budget(tmp_path) -> None:
    """The gate is a model call on every matching event. Somebody must pay for it."""
    store = EventStore(tmp_path)
    runtime = RuntimeShapedLikeAgentRuntime(spend=0.0)
    engine = AutonomousEventEngine(store, runtime)
    # Two calls fit inside the ceiling; the third is refused before the gateway
    # is touched, which is the whole point of bounding "being awake".
    store.put_subscription(_subscription(daily_triage_budget=TRIAGE_COST * 2))
    calls: list[str] = []
    llm = _real_gateway_triage_llm(calls)

    for index in range(5):
        await engine.process(_event(index), llm=llm)

    day = datetime.now(UTC).date().isoformat()
    assert len(calls) == 2
    assert store.window_spend("watch", day, kind="triage") == pytest.approx(TRIAGE_COST * 2)
    assert any(item["control"] == "daily_triage_budget" for item in store.refusals())


async def test_the_morning_report_states_a_real_bill(tmp_path) -> None:
    """`cost_of_watching` and `cost_of_doing` are the report's headline numbers."""
    store = EventStore(tmp_path)
    runtime = RuntimeShapedLikeAgentRuntime(spend=0.002)
    engine = AutonomousEventEngine(store, runtime)
    store.put_subscription(_subscription())
    llm = _real_gateway_triage_llm([])

    await engine.process(_event(1), llm=llm)

    totals = morning_report(store)["totals"]
    assert totals["cost_of_doing_usd"] == pytest.approx(0.002)
    assert totals["cost_of_watching_usd"] == pytest.approx(TRIAGE_COST)


def test_a_reply_that_reports_no_usage_is_still_not_free_by_assumption() -> None:
    """A shape carrying a real cost is read; a shape carrying nothing stays 0."""
    from s17code.economics.config import EconomicsConfig
    from s17code.events.engine import _run_spend_of, _spend_of

    pricing = EconomicsConfig.load().pricing

    # The controller-metered shape still works, unchanged.
    assert _spend_of({"metered_calls": [{"cost_usd": 0.003}]}, pricing) == pytest.approx(0.003)
    # BudgetedGateway.complete's priced shape.
    assert _spend_of({"cost": 0.004}, pricing) == pytest.approx(0.004)
    # GatewayClient.complete's shape: priced from the counts the gateway measured.
    assert _spend_of({"model": "gemini-3.1-flash", "input_tokens": 900,
                      "output_tokens": 120}, pricing) == pytest.approx(TRIAGE_COST)
    # A run result carries its ledger under `budget`.
    assert _run_spend_of({"budget": {"spent": 0.007}}) == pytest.approx(0.007)
    assert _run_spend_of({"spend_usd": 0.005}) == pytest.approx(0.005)
