"""Whether a deposit really did move between the taxpayer's own accounts.

Rule 22 excludes inter-account transfers from the comparison against declared
sales. A narrative reading "internal transfer", or "تحويل داخلي", is the
taxpayer's own word about the taxpayer's own money, and for a while it was
enough: anyone could take a deposit out of the test by typing it, and the
exclusion would leave behind a tidy, plausible reason nobody could check.

Two things are checked here, and they answer different halves of the same
question:

    the account a narrative names    against the accounts the taxpayer holds
    the counterparty it names        against the names the taxpayer trades under

Either one establishes it. Neither being answerable is **not** a third way of
establishing it - it is the honest third state, and the deposit stays in the
comparison while the auditor asks.

"Internal" is also not the same as "ours". A transfer inside one bank is still
internal to that bank when it goes to somebody else's account there, which is
precisely the case the word covers and the evidence does not. So the word is
never read here at all: what is read is the account or the party the line names,
and what decides is whether that thing is on a list somebody established.

**A close name establishes nothing.** "ABC Trading Est." beside a taxpayer
called "ABC Trading Co." is a question worth putting to an auditor and is put to
them; accepting it here would let a similarity score take money out of a test,
which is the keyword defect with an extra decimal place.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..domain import identity
from .bank_accounts import Known as KnownAccounts
from .bank_accounts import normalise as normalise_account
from .enums import OwnershipVerdict
from .taxpayer_names import Known as KnownNames


@dataclass(frozen=True, slots=True)
class Ownership:
    """Whether one line's counterparty is the taxpayer, and on what evidence."""

    verdict: OwnershipVerdict
    #: What the line named, as it named it. Empty where it named nothing.
    named: str = ""
    #: Why the verdict is what it is, written for an auditor to read on the row.
    #: Composed in Python from the two facts, never by a model.
    basis: str = ""
    #: A known name this one is close to, where the verdict is NOT_ESTABLISHED
    #: and something resembles it. A question for the auditor, never an answer.
    resembles: str = ""

    @property
    def established(self) -> bool:
        return self.verdict is OwnershipVerdict.ESTABLISHED

    @property
    def supports_exclusion(self) -> bool:
        """Whether this is evidence enough to take a deposit out of the comparison.

        Only the first verdict is. The other two are the two ways of not
        knowing, and a deposit excluded on either is a deposit excluded on the
        taxpayer's own say-so.
        """
        return self.established


def against(
    *,
    account_reference: str = "",
    counterparty_name: str = "",
    accounts: frozenset[str] = frozenset(),
    names: frozenset[str] = frozenset(),
) -> Ownership:
    """The same three states, decided from normalised references.

    The caller here is the rules layer, which holds the taxpayer's established
    accounts and trading names as normalised references rather than as the rows
    that established them - a rule has no business with an ORM row. The
    decision lives here rather than there so that there is one of it: a deposit
    the screen says stays in the comparison and a deposit the comparison keeps
    are kept on the same evidence, and the two layers cannot drift apart.

    They had drifted. The comparison checked the account and never the
    counterparty, and read a line that named *neither* as established - so a
    claim corroborated by nothing left the comparison while the same claim
    naming an account nobody had established stayed in it. The guard was
    defeated by naming less.
    """
    reference = (account_reference or "").strip()
    party = (counterparty_name or "").strip()

    if reference and normalise_account(reference) in accounts:
        return Ownership(
            OwnershipVerdict.ESTABLISHED,
            named=reference,
            basis=f"The line names account {reference}, which is established as the taxpayer's.",
        )

    if party and identity.normalise(party) in names:
        return Ownership(
            OwnershipVerdict.ESTABLISHED,
            named=party,
            basis=(
                f'The line names "{party}", which is one of the names the taxpayer is '
                "established to trade under."
            ),
        )

    if reference:
        return Ownership(
            OwnershipVerdict.NOT_ESTABLISHED,
            named=reference,
            basis=(
                f"The line names account {reference}. Nothing on this case establishes that it "
                "is an account of the taxpayer."
            ),
        )

    if party:
        return Ownership(
            OwnershipVerdict.NOT_ESTABLISHED,
            named=party,
            basis=f'The line names "{party}". Nothing on this case establishes that it is the taxpayer.',
        )

    return Ownership(
        OwnershipVerdict.UNKNOWN,
        basis=(
            "The line names neither an account nor a party, so there is nothing to check it "
            "against. A description saying only that a transfer is internal does not say whose "
            "account it went to."
        ),
    )


def of(
    *,
    account_reference: str = "",
    counterparty_name: str = "",
    accounts: KnownAccounts | None = None,
    names: KnownNames | None = None,
) -> Ownership:
    """What is established about the other side of one line.

    The account is tried first because it is the stronger evidence: an account
    number on the taxpayer's list came off a statement the auditor holds, while
    a name matching the taxpayer's is a name matching a name.

    The three states are :func:`against`'s. What is added here is the
    resemblance hint, which needs the rows rather than the references: a close
    name is a question for the auditor, and asking it needs the name it is
    close to.
    """
    reference = (account_reference or "").strip()
    party = (counterparty_name or "").strip()

    found = against(
        account_reference=reference,
        counterparty_name=party,
        accounts=frozenset(accounts.accounts) if accounts is not None else frozenset(),
        names=frozenset(names.names) if names is not None else frozenset(),
    )
    if found.verdict is not OwnershipVerdict.NOT_ESTABLISHED or found.named != party:
        return found

    close = names.resembling(party) if names is not None else None
    if close is None:
        return _whose_account(found, names)
    return Ownership(
        found.verdict,
        named=found.named,
        basis=(
            found.basis + f' It resembles "{close[0].name}", which is established - if they are '
            "the same entity, say so and the name is remembered."
        ),
        resembles=close[0].name,
    )


def _whose_account(found: Ownership, names: KnownNames | None) -> Ownership:
    """The same verdict, with the holder named where a statement names one.

    Nothing about the decision changes here. What changes is the sentence an
    auditor reads on the row: "the line names ABC and nothing establishes it is
    the taxpayer" is true and nearly useless, while "the line names ABC, and
    this statement is in the name of AAAA" is the same verdict carrying the
    evidence, and it is the difference between an auditor having to go and find
    out whose account it is and having been told.

    **And it stops at the fact.** "So the money came from somewhere else" is a
    conclusion this verdict does not support: ABC may be another name the
    taxpayer trades under that nobody has established yet, which is exactly
    what NOT_ESTABLISHED means. So the sentence names the holder and then says
    what would have to be true for the exclusion to stand, which is the
    question the auditor is being asked rather than an answer to it.

    Only where a statement said so. A holder an auditor typed is their judgement
    and is already covered by the ordinary sentence; quoting it back as though
    the document stated it would dress a judgement as a fact.
    """
    holders = names.on_a_statement if names is not None else ()
    if not holders or not found.named:
        return found
    whose = holders[0] if len(holders) == 1 else ", ".join(holders)
    return Ownership(
        found.verdict,
        named=found.named,
        basis=(
            found.basis + f" This statement is in the name of {whose}, so the exclusion holds "
            f'only if "{found.named}" is a name they also trade under.'
        ),
        resembles=found.resembles,
    )


def read(reading: object, accounts: KnownAccounts | None, names: KnownNames | None) -> Ownership:
    """The ownership of whatever one stored reading named."""
    return of(
        account_reference=getattr(reading, "account_reference", "") or "",
        counterparty_name=getattr(reading, "counterparty_name", "") or "",
        accounts=accounts,
        names=names,
    )


def read_against(reading: object, accounts: frozenset[str], names: frozenset[str]) -> Ownership:
    """The ownership of one stored reading, for a caller holding references.

    :func:`read`'s counterpart. Same two facts, same three states, and the
    resemblance hint left off because the rules layer has no screen to offer it
    on and would have to carry the rows to compose it.
    """
    return against(
        account_reference=getattr(reading, "account_reference", "") or "",
        counterparty_name=getattr(reading, "counterparty_name", "") or "",
        accounts=accounts,
        names=names,
    )


def resembling_candidates(readings: object, names: KnownNames | None) -> tuple[tuple[str, str], ...]:
    """Counterparties that resemble an established name, as (named, resembles).

    What a screen offers the auditor to confirm in one place, rather than
    leaving them to notice one row at a time. De-duplicated on the normalised
    form, because the question is about a party and not about a line.
    """
    if names is None:
        return ()
    found: dict[str, tuple[str, str]] = {}
    for reading in readings if isinstance(readings, list | tuple) else []:
        party = (getattr(reading, "counterparty_name", "") or "").strip()
        key = identity.normalise(party)
        if not key or key in found or names.holds(party):
            continue
        close = names.resembling(party)
        if close is not None:
            found[key] = (party, close[0].name)
    return tuple(found.values())


__all__ = ["Ownership", "against", "of", "read", "read_against", "resembling_candidates"]
