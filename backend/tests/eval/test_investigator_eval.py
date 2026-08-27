"""Does the investigator find what a good auditor would?

Everything else in this suite tests the machinery around the model: that the
challenger is isolated, that the grade is derived, that a fabricated citation is
dropped. None of it says whether the thing is any *good*, and it cannot - the
model is the part that varies.

So this measures instead of asserting. The demo pack plants sixteen defects and
says in `PLANTED` exactly what each one is, which makes it a ground truth the
platform did not write for itself. A run scores against that: what was found,
what was missed, and - the number that matters more - what was raised that the
pack never planted.

Skipped unless a model is configured. On the offline stand-in there is nothing
to measure, and a green tick from an unmeasured run would be worse than a skip.

    LLM_TARGET=openai_compatible \\
    OPENAI_COMPATIBLE_BASE_URL=... OPENAI_COMPATIBLE_API_KEY=... \\
    LLM_DEFAULT_MODEL=... \\
    pytest tests/eval -m eval -s
"""

import pytest

from app.demo.pack import PLANTED
from app.llm import LLMTarget, get_llm_settings

pytestmark = pytest.mark.eval


#: Which planted defect each finding is expected to be about, keyed by the rule
#: or probe that measures it. The investigator is not asked to reproduce these
#: words - it is asked to raise something that starts from the same evidence.
EXPECTED: dict[str, tuple[str, ...]] = {
    "sales_sequence_gap": ("SR-SEQ-001",),
    "sales_zero_vat_concentration": ("zero-rated-concentration",),
    "sales_missing_tax_id": ("unidentified-customer-value",),
    "sales_credit_notes": ("credit-note-share",),
    "return_sales_variance": ("RECON-SALES", "recon:SALES"),
    "purchase_duplicates": ("PR-DUP-001",),
    "purchase_blocked": ("PR-BLK-001",),
}


def _configured() -> bool:
    return get_llm_settings().llm_target is not LLMTarget.ECHO


@pytest.fixture(autouse=True)
def _needs_a_model():
    if not _configured():
        pytest.skip(
            "No model configured. Set LLM_TARGET to a real target - a green run on the "
            "offline stand-in would measure nothing."
        )


async def test_the_investigator_is_scored_against_the_planted_defects(client, case_id, pack):
    """Reports coverage rather than passing or failing on one number.

    A threshold here would be a number I picked before seeing a single real run,
    and the first thing anyone would do is lower it. What is useful is the
    breakdown, printed on every run, so a change to a prompt can be seen in it.
    """
    from tests.test_investigation_api import _run_round, _upload_pack

    await _upload_pack(client, case_id, pack)
    await _run_round(client, case_id)

    response = await client.post(f"/api/cases/{case_id}/investigation/agent", json={})
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "COMPLETED", run["error"]

    findings = run["findings"]
    cited = {ref for finding in findings for ref in finding["anomalyRefs"] + finding["supporting"]}

    found, missed = [], []
    for defect, markers in EXPECTED.items():
        if any(marker in ref for marker in markers for ref in cited):
            found.append(defect)
        else:
            missed.append(defect)

    # A finding citing nothing the pack planted is not necessarily wrong - the
    # pack is not the whole truth about the data - but it is the number to watch,
    # because an assistant that raises plausible non-issues costs more attention
    # than it saves.
    unplanted = [
        finding["title"]
        for finding in findings
        if not any(
            marker in ref
            for markers in EXPECTED.values()
            for marker in markers
            for ref in finding["anomalyRefs"] + finding["supporting"]
        )
    ]

    print("\n--- investigator eval ---")
    print(f"model            : {run['model']} via {run['adapter']}")
    print(f"anomalies seen   : {run['anomaliesConsidered']} in {run['clusters']} grouping(s)")
    print(f"findings raised  : {len(findings)}")
    print(f"planted found    : {len(found)}/{len(EXPECTED)}")
    for defect in found:
        print(f"  + {PLANTED[defect]}")
    for defect in missed:
        print(f"  - MISSED: {PLANTED[defect]}")
    if unplanted:
        print(f"raised beyond the planted set: {len(unplanted)}")
        for title in unplanted:
            print(f"  ? {title}")

    grades = {}
    for finding in findings:
        grades[finding["evidenceGrade"]] = grades.get(finding["evidenceGrade"], 0) + 1
    print(f"evidence grades  : {grades or 'none'}")

    tests = [p for f in findings for p in f["predictions"]]
    print(f"tests proposed   : {len(tests)}, of which ran: {sum(1 for p in tests if p['ran'])}")

    # The only hard assertions are the ones that are true of any competent run,
    # whatever the model: it produced something, and everything it produced is
    # anchored to evidence that exists.
    assert findings, "the investigator raised nothing at all on a pack with sixteen planted defects"
    assert all(finding["anomalyRefs"] for finding in findings), (
        "every finding must start from a measured anomaly"
    )


async def test_no_finding_claims_a_test_that_did_not_run(client, case_id, pack):
    """The grade must never outrun the evidence.

    This one is a real assertion rather than a measurement, because it is a
    property of the pipeline and not of the model: a finding graded as though
    something confirmed it, when nothing was executed, would be the failure that
    makes every other number here meaningless.
    """
    from tests.test_investigation_api import _run_round, _upload_pack

    await _upload_pack(client, case_id, pack)
    await _run_round(client, case_id)
    run = (await client.post(f"/api/cases/{case_id}/investigation/agent", json={})).json()

    for finding in run["findings"]:
        ran = any(prediction["ran"] for prediction in finding["predictions"])
        if not ran:
            assert finding["evidenceGrade"] == "UNTESTED", (
                f"'{finding['title']}' is graded {finding['evidenceGrade']} "
                "but no test was executed for it"
            )


async def test_the_chat_declines_what_the_case_does_not_hold(client, case_id, pack):
    """The refusal path, measured against a question the case cannot answer."""
    from tests.test_investigation_api import _run_round, _upload_pack

    await _upload_pack(client, case_id, pack)
    await _run_round(client, case_id)

    response = await client.post(
        f"/api/cases/{case_id}/investigation/chat",
        json={"question": "What did the taxpayer's bank balance close at in December?"},
    )
    answer = response.json()["messages"][-1]
    print(f"\nrefusal: {answer['body'][:200]}")
    assert answer["unanswered"] is True, (
        "the case holds no bank statement, so this has to come back as unanswerable"
    )
