"""What the deployment has actually asked a model to do.

The trace table has recorded every model call since the platform was built, and
until now the only way to read it was a database session. That put the answer
to "how many calls, how many tokens, how slow, how often did it fail" behind
credentials nobody carries, so in practice it was never asked.

The figures here are counted, never estimated. In particular no cost appears:
a price per token is not something this platform is told, and multiplying by a
rate nobody supplied would produce the most quotable number on the page out of
thin air.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert

from app.models import LLMTraceRecord

pytestmark = pytest.mark.anyio

USAGE = "/api/llm/usage"


async def trace(session, **overrides):
    """One recorded model call."""
    row = {
        "role": "AUDIT_REASONING_MODEL",
        "target": "echo",
        "adapter": "scripted",
        "model": "test-model",
        "occurred_at": datetime.now(UTC),
        "latency_ms": 100,
        "agent": "case_chat",
        "retrieval_sources": [],
        "input_tokens": 10,
        "output_tokens": 5,
        "total_tokens": 15,
        "fallback_used": False,
        "omitted_parameters": [],
        "error": None,
    }
    await session.execute(insert(LLMTraceRecord).values({**row, **overrides}))
    await session.commit()


class TestItCountsWhatHappened:
    async def test_an_empty_table_reports_no_calls_and_no_rate(self, client):
        """Not a zero error rate - there is nothing for it to be a rate of."""
        body = (await client.get(USAGE)).json()
        assert body["totals"]["calls"] == 0
        assert body["totals"]["error_rate"] is None
        assert body["breakdown"] == []

    async def test_calls_tokens_and_latency_are_summed(self, client, session):
        await trace(session, latency_ms=100, total_tokens=15)
        await trace(session, latency_ms=300, total_tokens=25)
        totals = (await client.get(USAGE)).json()["totals"]
        assert totals["calls"] == 2
        assert totals["total_tokens"] == 40
        assert totals["avg_latency_ms"] == 200
        assert totals["max_latency_ms"] == 300

    async def test_errors_are_counted_and_rated(self, client, session):
        await trace(session)
        await trace(session)
        await trace(session)
        await trace(session, error="the platform returned 500")
        totals = (await client.get(USAGE)).json()["totals"]
        assert totals["errors"] == 1
        assert totals["error_rate"] == 0.25

    async def test_fallbacks_are_counted_separately_from_errors(self, client, session):
        """A call that fell back succeeded. It is not a failure, and it is not nothing."""
        await trace(session, fallback_used=True)
        totals = (await client.get(USAGE)).json()["totals"]
        assert totals["fallbacks"] == 1
        assert totals["errors"] == 0


class TestGenerationAndEmbeddingsAreSeparated:
    """Two workloads with different shapes; an average across both describes neither."""

    async def test_the_split_counts_each_kind(self, client, session):
        await trace(session, role="EMBEDDING_MODEL", model="embed-model", latency_ms=20)
        await trace(session, role="EMBEDDING_MODEL", model="embed-model", latency_ms=40)
        await trace(session, role="AUDIT_REASONING_MODEL", latency_ms=5000)
        kinds = (await client.get(USAGE)).json()["by_kind"]
        assert kinds["embedding"]["calls"] == 2
        assert kinds["generation"]["calls"] == 1
        assert kinds["embedding"]["avg_latency_ms"] == 30
        assert kinds["generation"]["avg_latency_ms"] == 5000

    async def test_a_deployment_with_no_embeddings_says_so_by_absence(self, client, session):
        await trace(session)
        assert "embedding" not in (await client.get(USAGE)).json()["by_kind"]


class TestTheBreakdown:
    async def test_it_groups_by_role_of_default(self, client, session):
        await trace(session, role="EMBEDDING_MODEL")
        await trace(session, role="AUDIT_REASONING_MODEL")
        await trace(session, role="AUDIT_REASONING_MODEL")
        body = (await client.get(USAGE)).json()
        assert body["grouped_by"] == ["role"]
        # Ordered by call count, so the busiest is first.
        assert [row["key"] for row in body["breakdown"]] == [
            "AUDIT_REASONING_MODEL",
            "EMBEDDING_MODEL",
        ]

    @pytest.mark.parametrize("by", ["role", "model", "agent", "case", "prompt_version", "day"])
    async def test_every_offered_grouping_works(self, client, session, by):
        await trace(session, case_reference="VAT-2026-00001", prompt_version="1.1.0")
        body = (await client.get(USAGE, params={"by": by})).json()
        assert body["grouped_by"] == [by]
        assert body["breakdown"][0]["calls"] == 1

    async def test_an_unknown_grouping_is_refused_by_name(self, client):
        """The set is closed because the grouping reaches SQL."""
        body = (await client.get(USAGE, params={"by": "; drop table llm_traces"})).json()
        assert "Cannot group by" in body["error"]
        assert "role" in body["error"]

    async def test_a_null_group_key_is_reported_as_null_not_dropped(self, client, session):
        """A call with no agent recorded is still a call that happened.

        The named field carries the value, so absent stays absent and is never
        confused with the empty string. "key" is the display string beside it,
        where a null has to render as something a person can see.
        """
        await trace(session, agent=None)
        rows = (await client.get(USAGE, params={"by": "agent"})).json()["breakdown"]
        assert len(rows) == 1, "a row with no agent must still be counted"
        assert rows[0]["agent"] is None
        assert rows[0]["calls"] == 1


class TestTheWindow:
    async def test_calls_outside_the_window_are_excluded(self, client, session):
        await trace(session, occurred_at=datetime.now(UTC) - timedelta(days=30))
        await trace(session)
        assert (await client.get(USAGE, params={"days": 7})).json()["totals"]["calls"] == 1
        assert (await client.get(USAGE, params={"days": 60})).json()["totals"]["calls"] == 2

    async def test_the_window_is_reported_with_the_figures(self, client):
        """A total without the period it covers is not a measurement."""
        window = (await client.get(USAGE, params={"days": 3})).json()["window"]
        assert window["days"] == 3
        assert window["from"] and window["to"]

    @pytest.mark.parametrize("days", [0, 91, -1])
    async def test_an_out_of_range_window_is_refused(self, client, days):
        assert (await client.get(USAGE, params={"days": days})).status_code == 422


class TestItInventsNothing:
    async def test_no_cost_is_reported_anywhere(self, client, session):
        """The platform is never told a price. A computed one would be fiction."""
        await trace(session)
        body = (await client.get(USAGE)).json()
        assert "cost" not in str(body).lower()

    async def test_tokens_the_platform_did_not_report_stay_null(self, client, session):
        """Absent is not zero. A model that reported no usage did not use none."""
        await trace(session, input_tokens=None, output_tokens=None, total_tokens=None)
        totals = (await client.get(USAGE)).json()["totals"]
        assert totals["total_tokens"] is None


class TestCombinedGroupings:
    """Which model served which role - a question neither dimension answers alone.

    Grouping by role hides that a role's calls were split across two models
    partway through the period, which is exactly what happens when a deployment
    is repointed. Grouping by model hides which workload spent them.
    """

    async def test_two_dimensions_group_together(self, client, session):
        await trace(session, role="EMBEDDING_MODEL", model="bge-m3")
        await trace(session, role="EMBEDDING_MODEL", model="gemini-embedding-2")
        await trace(session, role="EMBEDDING_MODEL", model="gemini-embedding-2")
        body = (await client.get(USAGE, params={"by": "role,model"})).json()
        assert body["grouped_by"] == ["role", "model"]
        rows = {(row["role"], row["model"]): row["calls"] for row in body["breakdown"]}
        assert rows == {
            ("EMBEDDING_MODEL", "gemini-embedding-2"): 2,
            ("EMBEDDING_MODEL", "bge-m3"): 1,
        }

    async def test_each_dimension_is_named_as_well_as_joined(self, client, session):
        """Named so it can be filtered; joined so it reads as one line."""
        await trace(session, role="AUDIT_REASONING_MODEL", model="gpt-5")
        row = (await client.get(USAGE, params={"by": "role,model"})).json()["breakdown"][0]
        assert row["role"] == "AUDIT_REASONING_MODEL"
        assert row["model"] == "gpt-5"
        assert row["key"] == "AUDIT_REASONING_MODEL · gpt-5"

    async def test_tokens_are_summed_within_the_combination(self, client, session):
        await trace(session, role="AUDIT_REASONING_MODEL", model="gpt-5", total_tokens=100)
        await trace(session, role="AUDIT_REASONING_MODEL", model="gpt-5", total_tokens=250)
        await trace(session, role="AUDIT_REASONING_MODEL", model="other", total_tokens=7)
        rows = {
            row["model"]: row["total_tokens"]
            for row in (await client.get(USAGE, params={"by": "role,model"})).json()["breakdown"]
        }
        assert rows == {"gpt-5": 350, "other": 7}

    async def test_whitespace_and_empty_parts_are_tolerated(self, client, session):
        await trace(session)
        body = (await client.get(USAGE, params={"by": " role , model ,"})).json()
        assert body["grouped_by"] == ["role", "model"]

    async def test_one_bad_dimension_refuses_the_whole_request(self, client):
        """Naming only the offending part, rather than the whole string."""
        body = (await client.get(USAGE, params={"by": "role,nonsense"})).json()
        assert "'nonsense'" in body["error"]
        assert "role" in body["error"]

    async def test_an_empty_grouping_is_refused(self, client):
        assert "Cannot group by" in (await client.get(USAGE, params={"by": " , "})).json()["error"]

    async def test_a_null_half_of_a_pair_is_kept_distinct(self, client, session):
        """A call with no agent is still a call, and not the empty string."""
        await trace(session, agent=None, model="gpt-5")
        row = (await client.get(USAGE, params={"by": "agent,model"})).json()["breakdown"][0]
        assert row["agent"] is None
        assert row["key"] == "- · gpt-5"
