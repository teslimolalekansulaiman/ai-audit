"""The audit period is the case's, and a rule that lacks one says so.

The cut-off rule declined with "The period under audit could not be determined
from the VAT return" on a case that states no period. The sentence was wrong
about where the period comes from - rule 2's third half: facts about the file
come from the case, not from a document that may be absent - and it sent the
auditor to upload a return that would not have helped. Its sibling on the
register rules already said it the right way round.
"""

from app.investigation.enums import RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import case, row


class TestACaseWithNoPeriod:
    def test_the_cutoff_check_names_the_case_not_the_return(self):
        rule = get_rule("SR-CUT-001")
        assert rule is not None
        out = rule.evaluate(case(sales=[row("SI-1")], period=(None, None)))
        assert out.status is RuleStatus.NOT_RUN
        assert "This case states no audit period" in (out.skipped_reason or "")
        assert "VAT return" not in (out.skipped_reason or "")
