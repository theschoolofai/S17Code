"""The evidence review prompt is bounded in total, not only per outcome.

REVIEW_CLIP_CHARS bounds one outcome. A wide research graph multiplies it: a
13-node Arbiter run carrying page text in every researcher result built a
604,780-character (~151k token) review prompt, and the reviewer stopped
returning its `{ready, missing}` schema at all — the run failed with
"evidence review must return ready:boolean and missing:array" while holding
thirteen perfectly good outcomes.
"""

from __future__ import annotations

import json

import pytest

from s17code.capabilities import default_registry
from s17code.core.live_graph import GraphSnapshot
from s17code.planner import GeneralAgentPlanner


async def _never(prompt: str, system: str):  # the planner is never called here
    raise AssertionError("no model call expected")


def _planner(**kwargs) -> GeneralAgentPlanner:
    return GeneralAgentPlanner(_never, default_registry(), goal="compare three datastores", **kwargs)


def _graph(node_count: int, result_chars: int) -> GraphSnapshot:
    nodes = {
        f"res_{i}": {"id": f"res_{i}", "skill": "researcher", "input": {"query": f"q{i}"},
                     "state": "succeeded", "result": {"text": "x" * result_chars}}
        for i in range(node_count)
    }
    return GraphSnapshot(run_id="r", nodes=nodes, edges=[], finished=False)


def test_a_wide_graph_does_not_build_an_unbounded_review_prompt():
    prompt = _planner()._review_prompt(_graph(13, 60_000))
    assert len(prompt) < GeneralAgentPlanner.REVIEW_TOTAL_CHARS * 1.2, len(prompt)
    # Every outcome is still represented; none is dropped to make room.
    payload = json.loads(prompt)
    assert len(payload["completed_evidence"]) == 13


def test_a_narrow_graph_keeps_the_full_per_outcome_ceiling():
    """The 8,223-character content outcome that a 4,000 clip once mutilated must
    still arrive whole when the graph is small."""
    prompt = _planner()._review_prompt(_graph(1, 8_223))
    assert "…<" not in prompt


@pytest.mark.parametrize(("count", "expected"), [(0, 60_000), (1, 60_000), (2, 60_000),
                                                 (13, 150_000 // 13), (100, 8_000)])
def test_the_share_is_the_ceiling_until_the_total_binds(count, expected):
    assert _planner()._review_share(count) == expected


def test_the_budget_is_configurable(monkeypatch):
    monkeypatch.setenv("S17_REVIEW_TOTAL_CHARS", "40000")
    assert _planner()._review_share(4) == 10_000
