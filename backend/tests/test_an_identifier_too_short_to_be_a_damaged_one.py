"""The commonest substitution in a real export, and the one the test missed.

`profile.py` establishes that a register's counterparty identifiers were
replaced before the file was sent, so the checks that read them are reported as
findings about the export rather than about the taxpayer. It decided this by
length, against a constant of five tested strictly - which reads as "1, 2, 3",
the placeholders it was first written against.

Real exports do something else. They write a short code that looks like an
identifier: five digits, sequential, one per counterparty. The test missed it by
a single character, so on the register that prompted this every one of the
sixty-four supplier identifiers was five digits long, the observation did not
fire at all, and the input tax rule reported the whole of a 225,127.46 claim as
unsupported because the file had been scrubbed.

The threshold is now derived rather than chosen. A KSA VAT registration number
is fifteen digits and a TIN is ten; a mistyped or truncated one lands near that,
and a value missing more than half its digits is not a damaged identifier but a
different value standing in for one.

**A name series was tried here and taken out again.** "Customer 22" and
"Supplier 13" are the same substitution written in the name column, and a
structural test for them - one stem carrying the population, differing only by a
number - fires just as readily on a register whose counterparties genuinely
share a stem. Separating the two needs a list of words like "Customer", which is
an English list, and the next register writes them in Arabic. Rule 1 forbids it
and the identifier signal covers both registers on its own.
"""

from app.domain.ksa import TIN_LENGTH, VAT_LENGTH
from app.rules.profile import PLACEHOLDER_LENGTH, ObservationKind, profile
from tests.spec_fixtures import case, row


def register(ids, *, names=None):
    """A register whose counterparties carry the identifiers given."""
    return [
        row(
            f"PI-{i:04d}",
            row_id=i,
            counterparty_tax_id=value,
            counterparty_name=(names[i - 1] if names else f"Riyadh Trading Company {i}"),
        )
        for i, value in enumerate(ids, start=1)
    ]


def observed(rows):
    found = profile(case(purchases=rows))
    return [o for o in found if o.kind is ObservationKind.ANONYMISED]


class TestTheThresholdComesFromTheRegistrationNumber:
    def test_it_is_half_the_digits_of_one(self):
        """Derived, so the reason it is what it is survives being read."""
        assert PLACEHOLDER_LENGTH == VAT_LENGTH // 2

    def test_which_is_short_of_the_shortest_real_identifier(self):
        """A TIN is the shorter of the two ZATCA issues, and this is well below
        it - so nothing damaged can reach the threshold by losing a digit."""
        assert PLACEHOLDER_LENGTH < TIN_LENGTH


class TestTheFiveDigitCodeThatUsedToBeMissed:
    def test_a_register_of_them_is_recognised_as_scrubbed(self):
        """The shape that prompted this: 31123, 31124, 31125 and so on."""
        got = observed(register([str(31123 + i) for i in range(20)]))

        assert len(got) == 1
        assert "tax identifiers" in got[0].statement

    def test_the_statement_says_what_it_measured_against(self):
        got = observed(register([str(31123 + i) for i in range(20)]))

        assert f"{PLACEHOLDER_LENGTH} digits or fewer" in got[0].statement
        assert f"{VAT_LENGTH} a registration number has" in got[0].statement

    def test_it_reaches_every_row_it_found(self):
        rows = register([str(31123 + i) for i in range(20)])
        got = observed(rows)

        assert len(got[0].covers) == 20

    def test_and_withholds_the_checks_that_read_an_identifier(self):
        """Including the input tax rule, which is the one that reported a whole
        quarter's claim as unsupported."""
        got = observed(register([str(31123 + i) for i in range(20)]))

        assert got[0].suppresses
        assert "VAT-MATH-012" in got[0].qualifies


class TestADamagedIdentifierIsNotASubstitution:
    """The other half. A register that lost a digit somewhere is a register
    with a typo in it, and reporting it as scrubbed would withhold the checks
    that were about to say so."""

    def test_a_full_registration_number_is_not_one(self):
        assert observed(register([f"3001234567{i:04d}"[:15] for i in range(1, 21)])) == []

    def test_nor_is_one_a_digit_short(self):
        assert observed(register([f"30012345670{i:03d}"[:14] for i in range(1, 21)])) == []

    def test_nor_is_a_bare_ten_digit_tin(self):
        assert observed(register([f"300123{i:04d}" for i in range(1, 21)])) == []

    def test_a_handful_of_short_ones_among_real_ones_is_rows_not_a_file(self):
        """Prevalence is what separates a scrubbed export from a few bad rows,
        and a few bad rows are what the rules are for."""
        ids = [f"3001234567{i:04d}"[:15] for i in range(1, 18)] + ["311", "312", "313"]

        assert observed(register(ids)) == []


class TestANameSharedAcrossAPopulationIsNotEvidence:
    """What was tried and taken out. These names are one stem and a dense run of
    numbers, which is exactly the shape a generated series has - and this
    register is real."""

    def test_a_shared_stem_with_real_identifiers_raises_nothing(self):
        rows = register(
            [f"3001234567{i:04d}"[:15] for i in range(1, 21)],
            names=[f"Riyadh Trading Company {i}" for i in range(1, 21)],
        )

        assert observed(rows) == []

    def test_the_identifiers_are_what_decides_it(self):
        """The same names, with the identifiers replaced. What changed is the
        column the observation is actually about."""
        rows = register(
            [str(31123 + i) for i in range(20)],
            names=[f"Riyadh Trading Company {i}" for i in range(1, 21)],
        )

        assert len(observed(rows)) == 1
