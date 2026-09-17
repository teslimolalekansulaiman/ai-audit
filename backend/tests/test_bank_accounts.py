"""Which bank accounts are the taxpayer's, and what rests on knowing.

One comparison turns entirely on this. A credit described as a transfer from
account 800008 leaves the bank-against-sales population only if 800008 is the
taxpayer's own account - and the description saying so was written by the party
under audit. Without a list, anyone could drop a deposit out of the test by
typing "internal transfer" beside it, and it would go with a tidy reason nobody
could check.

With a list, the same line splits two ways, and the second is often the more
interesting: an account on the list is an evidenced exclusion, and one that is
not is a claim of internal that nothing supports.
"""

from __future__ import annotations

import pytest

from app.investigation import bank_accounts as accounts
from app.investigation.enums import AccountSource
from app.models import Taxpayer


class TestTwoSpellingsOfOneAccount:
    """A reference is compared with its separators taken out.

    Not a parse. An IBAN's structure is a standard and an internal account
    number is not, so the one safe operation is to drop what separates the
    parts and compare what is left. Anything more would be assuming a banking
    system.
    """

    def test_spacing_does_not_make_a_second_account(self):
        assert accounts.normalise("SA03 8000 0000 6080 1016 7519") == accounts.normalise(
            "SA0380000000608010167519"
        )

    def test_punctuation_does_not_either(self):
        assert accounts.normalise("800-008") == accounts.normalise("800008")

    def test_case_does_not_either(self):
        assert accounts.normalise("sa0380") == accounts.normalise("SA0380")

    def test_nothing_normalises_to_nothing(self):
        for empty in (None, "", "   ", "--"):
            assert accounts.normalise(empty) == ""

    def test_digits_that_differ_are_different_accounts(self):
        assert accounts.normalise("800008") != accounts.normalise("800009")


class TestWhatTheSetAnswers:
    @pytest.fixture
    def held(self):
        class Row:
            def __init__(self, reference, source):
                self.reference = reference
                self.source = source

        return accounts.Known(
            {
                "800008": Row("800008", AccountSource.STATEMENT),
                "900009": Row("900009", AccountSource.AUDITOR),
            }
        )

    def test_an_account_held_is_recognised_however_it_is_written(self, held):
        assert held.holds("800 008")
        assert held.holds("800-008")

    def test_an_account_not_held_is_not(self, held):
        assert not held.holds("700007")

    def test_the_basis_travels_with_it(self, held):
        """An exclusion resting on a statement and one resting on somebody's
        word are different evidence for the same fact."""
        assert held.basis("800008") is AccountSource.STATEMENT
        assert held.basis("900009") is AccountSource.AUDITOR
        assert held.basis("700007") is None

    def test_only_the_statements_count_as_evidenced(self, held):
        assert held.evidenced == ("800008",)

    def test_unknown_names_each_account_once(self, held):
        """The question this produces lists the accounts, not the lines."""
        found = held.unknown(["700007", "700 007", "800008", "600006", "700007"])
        assert found == ("700007", "600006")

    def test_a_line_that_named_no_account_is_not_an_unknown_account(self, held):
        """Asking the taxpayer about nothing wastes the round."""
        assert held.unknown([None, "", "   "]) == ()

    def test_an_empty_set_makes_everything_unknown(self):
        empty = accounts.Known({})
        assert not empty.holds("800008")
        assert empty.unknown(["800008"]) == ("800008",)
        assert empty.evidenced == ()


class TestReadingIsTheModelsAndMembershipIsPythons:
    def test_references_are_taken_from_what_the_classification_reported(self):
        """No pattern for "an account number" exists anywhere in Python.

        One would be a pattern for one banking system's account numbers, and
        for whichever language the narrative happens to be written in.
        """

        class Verdict:
            def __init__(self, reference):
                self.account_reference = reference

        found = accounts.references_in(
            [Verdict("800008"), Verdict(""), Verdict(None), Verdict(" 900009 ")]
        )
        assert found == ("800008", "900009")

    def test_a_verdict_that_named_none_contributes_nothing(self):
        class Bare:
            pass

        assert accounts.references_in([Bare()]) == ()


# ------------------------------------------------------------ against a database
@pytest.fixture
async def taxpayer(session):
    record = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(record)
    await session.flush()
    return record


class TestRememberingAnAccount:
    async def test_it_is_held_afterwards(self, session, taxpayer):
        await accounts.remember(session, taxpayer.id, "800008", source=AccountSource.STATEMENT)
        assert (await accounts.known(session, taxpayer.id)).holds("800008")

    async def test_a_second_spelling_is_not_a_second_account(self, session, taxpayer):
        await accounts.remember(session, taxpayer.id, "800008", source=AccountSource.STATEMENT)
        again = await accounts.remember(
            session, taxpayer.id, "800 008", source=AccountSource.AUDITOR
        )
        assert again is None
        assert len((await accounts.known(session, taxpayer.id)).accounts) == 1

    async def test_a_later_claim_never_downgrades_the_first(self, session, taxpayer):
        """A statement is the stronger evidence and must not be quietly
        replaced when somebody later types the same account in."""
        await accounts.remember(session, taxpayer.id, "800008", source=AccountSource.STATEMENT)
        await accounts.remember(session, taxpayer.id, "800008", source=AccountSource.AUDITOR)
        assert (await accounts.known(session, taxpayer.id)).basis("800008") is AccountSource.STATEMENT

    async def test_a_blank_reference_records_nothing(self, session, taxpayer):
        assert await accounts.remember(session, taxpayer.id, "  ", source=AccountSource.AUDITOR) is None
        assert (await accounts.known(session, taxpayer.id)).accounts == {}

    async def test_the_auditors_word_is_recorded_as_the_auditors_word(self, session, taxpayer):
        """Accepted without a statement, and the screen has to be able to say
        so: the exclusion rests on their judgement rather than on a file."""
        await accounts.remember(
            session, taxpayer.id, "900009", source=AccountSource.AUDITOR, by="A. Auditor"
        )
        held = await accounts.known(session, taxpayer.id)
        assert held.basis("900009") is AccountSource.AUDITOR
        assert held.evidenced == ()
        assert held.accounts["900009"].confirmed_by == "A. Auditor"

    async def test_one_taxpayers_accounts_are_not_anothers(self, session, taxpayer):
        other = Taxpayer(
            name="Second Co",
            tin="3009999999",
            vat_number="300999999900003",
            contact_phone="+966500000001",
            contact_address="Jeddah",
            email="finance@second.test",
        )
        session.add(other)
        await session.flush()
        await accounts.remember(session, taxpayer.id, "800008", source=AccountSource.STATEMENT)
        assert not (await accounts.known(session, other.id)).holds("800008")
