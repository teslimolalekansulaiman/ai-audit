"""A Critical saying the register disagreed, over a reconciliation that closed.

A real case put the sales register and the VAT return side by side and they
agreed to the riyal: SAR 1,150,000 against SAR 1,150,000, and SAR 127,500 of
output tax against SAR 127,500. The reconciliation screen said so. The findings
screen, on the same round, carried:

    Critical - The sales register adds up to a different figure from the one
    declared on the return. Amount affected 322,500.00, VAT impact 22,500.00.

Neither figure came from the register. SALES-RECON lists two trial balance
checks as corroboration - revenue in the books against declared sales, and the
output VAT control account against the return - and both of them fired, at
300,000.00 and 22,500.00. Their sum is the 322,500.00 on the card.

Two things let that happen, and both are about the generic consolidation rather
than about this flag:

**Corroboration raised the flag by itself.** A rule listed as corroborating is
evidence for the same conclusion reached another way, and a flag's title is a
claim about the rules it is named for. Where the named rules all passed, the
only thing left to report was two checks about a different pair of documents,
under a headline about the register.

**And it set the amounts the code says it never sets.** ``context_rules`` is
documented as "they raise it and are listed against it, but never add to its
amounts", and the exclusion that implemented it was undone one line later by a
fallback to the full supporting set.

What is not lost: the trial balance checks are exceptions in their own right
and stay on the exception log, and the difference they found is on the
reconciliation beside them with its own ask. What goes is a Critical asserting
something the same screen disproves.
"""

from __future__ import annotations

from decimal import Decimal

from app.investigation.enums import RuleStatus
from app.investigation.flags import DEFINITIONS_BY_CODE, consolidate
from app.rules.registry import ExecutedRule, RuleOutcome, get_rule


def _fired(code: str, *, amount: Decimal | None = None, vat: Decimal | None = None) -> ExecutedRule:
    rule = get_rule(code)
    assert rule is not None, f"{code} is not a rule any more"
    return ExecutedRule(
        rule=rule,
        outcome=RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{code} fired",
            records_evaluated=1,
            amount_affected=amount,
            vat_impact=vat,
        ),
    )


def _flag(code: str, fired: list[ExecutedRule]):
    return next((f for f in consolidate(fired) if f.definition.code == code), None)


#: The two trial balance checks SALES-RECON lists as corroboration. Read from
#: the definition rather than written out, so a change to which rules
#: corroborate it is a change this test follows rather than one it misses.
CORROBORATING = DEFINITIONS_BY_CODE["SALES-RECON"].context_rules


class TestCorroborationDoesNotRaiseAFlagByItself:
    def test_the_books_disagreeing_raises_no_finding_about_the_register(self):
        """The case as it happened: the register checks passed and the trial
        balance checks did not."""
        fired = [
            _fired(CORROBORATING[0], amount=Decimal("300000.00")),
            _fired(CORROBORATING[1], vat=Decimal("22500.00")),
        ]

        assert _flag("SALES-RECON", fired) is None

    def test_but_the_register_disagreeing_still_does(self):
        """The flag is not weakened - only the claim it makes is kept true."""
        found = _flag("SALES-RECON", [_fired("RC-SAL-001", amount=Decimal("50000.00"))])

        assert found is not None
        assert found.amount_affected == Decimal("50000.00")

    def test_and_corroboration_is_still_listed_against_a_flag_that_was_raised(self):
        """Listed, which is what corroborating means. A trial balance check that
        agrees with a register check is worth an auditor seeing beside it."""
        fired = [
            _fired("RC-SAL-001", amount=Decimal("50000.00")),
            _fired(CORROBORATING[0], amount=Decimal("300000.00")),
        ]
        found = _flag("SALES-RECON", fired)

        assert found is not None
        assert {r.rule.spec.code for r in found.supporting} == {"RC-SAL-001", CORROBORATING[0]}

    def test_but_it_does_not_add_to_the_amounts(self):
        """What context_rules has always said it does. The same difference
        measured a second way is one problem, not two - and the fallback that
        restored it made the flag report 350,000.00 for a 50,000.00 gap."""
        fired = [
            _fired("RC-SAL-001", amount=Decimal("50000.00")),
            _fired(CORROBORATING[0], amount=Decimal("300000.00")),
        ]
        found = _flag("SALES-RECON", fired)

        assert found is not None
        assert found.amount_affected == Decimal("50000.00")


class TestWhatTheChangeMustNotBreak:
    def test_a_flag_with_no_corroboration_is_untouched(self):
        """Fourteen of the fifteen flags list none, so this is most of them."""
        found = _flag("PURCHASE-RECON", [_fired("RC-PUR-001", amount=Decimal("1000.00"))])

        assert found is not None
        assert found.amount_affected == Decimal("1000.00")

    def test_an_analytical_rule_firing_alone_still_carries_its_figures(self):
        """The fallback has a second job and it is a good one: an analytical
        rule summarises what the primary rules reported, so it does not add to
        their amounts - but where it is the only thing that fired, its figures
        are the only ones there are."""
        found = _flag("ZERO-VAT-TREATMENT", [_fired("AN-ZRO-001", amount=Decimal("300000.00"))])

        assert found is not None
        assert found.amount_affected == Decimal("300000.00")

    def test_every_corroborating_rule_is_one_this_flag_is_not_named_for(self):
        """The property that makes the rule above sound rather than arbitrary.

        A rule may sit in both lists, and then it is corroboration: the point of
        the second list is to say which of the contributing rules are evidence
        from another angle rather than the thing the title claims.
        """
        for definition in DEFINITIONS_BY_CODE.values():
            for code in definition.context_rules:
                rule = get_rule(code)
                assert rule is not None, f"{definition.code} corroborates by a rule that is gone: {code}"
