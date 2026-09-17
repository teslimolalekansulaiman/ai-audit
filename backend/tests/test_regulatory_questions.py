"""A provision that reaches the file, put to the investigation as a question.

The wire between the corpus sweep and everything else. What is tested is that a
candidate arrives as a question like any other - same gate, same challenger,
same queue - and that the one thing which stops it producing wrong findings
travels with it.

    the exceptions travel            a provision applied without the conditions
                                     it states produces findings that are wrong
    a rule is its own question       one article states several, and two of them
                                     are two questions, not one listed twice
    nothing engaged is not a question a record that an article was looked at and
                                     reached nothing belongs on coverage
    it is read, never measured       the sweep is a model reading the law against
                                     descriptions, and the panel must say so
"""

from decimal import Decimal

from app.investigation.enums import SignalOrigin
from app.investigation.models import RegulatoryCandidate
from app.investigation.regulatory_signals import to_signal


def _candidate(**kw) -> RegulatoryCandidate:
    fields = {
        "citation_id": "VAT_IRR-A50",
        "document_code": "VAT_IRR",
        "article_number": 50,
        "article_title": "A title",
        "obligation": "The obligation the screening recorded.",
        "rule": "The first of the article's requirements.",
        "criteria": "Lines describing the kind of thing the provision names.",
        "dataset": "PURCHASE_REGISTER",
        "disqualifying_facts": ["A condition the provision itself states."],
        "what_would_settle_it": "The underlying invoices.",
        "engaged_rows": [{"ref": "row-12", "reason": "because"}, {"ref": "row-19", "reason": "because"}],
        "excluded_rows": [],
        "unclear_rows": [],
        "lines_examined": 200,
        "population": 4200,
        "amount": Decimal("40000.00"),
        "vat_at_risk": Decimal("6000.00"),
    }
    fields.update(kw)
    return RegulatoryCandidate(**fields)


class TestWhatBecomesAQuestion:
    def test_a_candidate_with_engaged_lines_becomes_one(self):
        signal = to_signal(_candidate())

        assert signal is not None
        assert signal.origin is SignalOrigin.REGULATORY_CONDITION
        assert signal.amount == Decimal("6000.00")

    def test_a_candidate_that_engaged_nothing_is_only_a_coverage_record(self):
        """An article examined and found to reach no line answers "what else
        did you look at". Turning it into a question would bury the ones that
        mean something under seventy-eight that do not.
        """
        assert to_signal(_candidate(engaged_rows=[])) is None

    def test_it_is_read_and_never_measured(self):
        """A model read the law against descriptions. The panel has to be able
        to say that, rather than showing it beside a reconciliation."""
        assert to_signal(_candidate()).measured is False


class TestTheExceptionsTravel:
    def test_the_provisions_own_conditions_reach_the_question(self):
        """The single most important thing on this signal.

        A provision applied without the conditions it states produces findings
        that are wrong, and the challenger arguing against the hypothesis is
        exactly who needs them. Left on the regulatory screen they reach nobody
        who is deciding.
        """
        signal = to_signal(_candidate())
        assert signal.detail["exceptions_the_provision_states"] == "A condition the provision itself states."

    def test_several_conditions_all_travel(self):
        signal = to_signal(_candidate(disqualifying_facts=["First.", "Second.", "Third."]))
        assert signal.detail["exceptions_the_provision_states"] == "First.; Second.; Third."

    def test_a_provision_stating_none_says_nothing_rather_than_an_empty_string(self):
        signal = to_signal(_candidate(disqualifying_facts=[]))
        assert "exceptions_the_provision_states" not in signal.detail

    def test_what_would_settle_it_travels_too(self):
        signal = to_signal(_candidate())
        assert signal.detail["would_settle_it"] == "The underlying invoices."


class TestOneArticleManyQuestions:
    def test_two_rules_of_one_article_are_two_questions(self):
        """The decomposition would be pointless if they collapsed here.

        Keyed on the citation alone, the second rule examined would land on the
        first one's question and everything about it would be lost.
        """
        first = to_signal(_candidate(rule="The first requirement."))
        second = to_signal(_candidate(rule="The second requirement."))
        assert first.key != second.key

    def test_the_same_rule_swept_twice_is_the_same_question(self):
        """A later sweep must find the question already open rather than
        raising a second beside it."""
        first = to_signal(_candidate(vat_at_risk=Decimal("6000.00")))
        second = to_signal(_candidate(vat_at_risk=Decimal("9000.00")))
        assert first.key == second.key

    def test_an_article_stating_one_rule_keys_on_its_citation(self):
        signal = to_signal(_candidate(rule=""))
        assert signal.key == "law:VAT_IRR-A50"


class TestWhatTheStatementSays:
    def test_it_names_the_rule_and_counts_the_lines(self):
        signal = to_signal(_candidate())
        assert "The first of the article's requirements" in signal.statement
        assert "2 line(s)" in signal.statement
        assert "purchase register" in signal.statement

    def test_lines_nobody_could_decide_are_said_out_loud(self):
        """A classification that could not decide a third of what it read is a
        different claim from one that decided all of it, and the count of
        engaged lines hides the difference completely."""
        signal = to_signal(_candidate(unclear_rows=[{"ref": f"row-{n}"} for n in range(60)]))
        assert "A further 60 line(s) could not be decided" in signal.statement

    def test_a_clean_classification_claims_no_uncertainty(self):
        assert "could not be decided" not in to_signal(_candidate()).statement

    def test_the_figures_come_from_the_sweeps_own_counting(self):
        """Every one of them was summed in Python from the rows the classifier
        named, and none was produced by a model."""
        detail = to_signal(_candidate()).detail
        assert detail["vat_impact"] == "6000.00"
        assert detail["amount_affected"] == "40000.00"
        assert detail["lines_examined"] == "200"
        assert detail["population"] == "4200"

    def test_the_lines_travel_so_an_auditor_can_open_them(self):
        assert to_signal(_candidate()).detail["lines"] == "row-12, row-19"

    def test_the_article_is_named(self):
        assert to_signal(_candidate()).detail["article"] == "VAT_IRR article 50"
