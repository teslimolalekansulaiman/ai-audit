"""A hundred and nineteen accounts, worked as the comparisons that read them.

One row per account is a screen nobody can start. Forty-one headings, one per
role, is worse: thirty-six of them hold nothing on any given chart and the five
that matter are scattered among them. The auditor's actual question is neither -
it is which accounts have to be settled before the books can be put against the
return, and what settling them buys.

So the roles are grouped by the comparison that reads them, and the grouping is
what an auditor confirms in one decision. Which makes the grouping table a second
statement of something the bridges already say, and the guard below is the whole
reason it is safe to keep: a role a comparison reads and no group claims is an
account an auditor is never asked about, and the comparison then declines forever
over a screen that says everything is settled.
"""

import inspect
import re

import pytest

import app.rules.recon_bridges  # noqa: F401  - registers the builders
from app.domain.accounts import ROLES, AccountRole, family
from app.investigation import classification, reading_groups
from app.investigation.enums import ReconciliationKind
from app.rules.recon_runner import builder_for

#: Every comparison that reads the books, so a new one is covered by this file
#: the moment it is registered rather than when somebody remembers to add it.
BOOKS = [kind for kind in ReconciliationKind if "BOOKS" in kind.value and builder_for(kind)]


def _roles_read_by(kind: ReconciliationKind) -> set[AccountRole]:
    """The roles a comparison's builder names, read off the builder itself.

    From the source rather than from a declaration beside it, because a
    declaration beside it is exactly the thing that drifts. A role the bridge
    started reading last week is in here today.

    Families expand, because ``by_role`` does: a bridge asking for RECEIVABLES
    reads the domestic and the export ones too, so all three have to be somewhere
    an auditor can confirm them.
    """
    source = inspect.getsource(builder_for(kind))
    named = {
        AccountRole(name)
        for name in re.findall(r"AccountRole\.([A-Z_]+)", source)
        if name in AccountRole.__members__
    }
    return {role for named_role in named for role in family(named_role)}


class TestEveryRoleAComparisonReadsIsInAGroup:
    @pytest.mark.parametrize("kind", BOOKS, ids=lambda k: k.value)
    def test_the_group_that_holds_its_roles_says_it_opens_it(self, kind):
        """The guard. A role this comparison sums, in a group that does not name
        the comparison, is an auditor confirming accounts without being told what
        it buys - and, worse, a comparison whose accounts may be spread across two
        decisions so that confirming either leaves it declining."""
        for role in _roles_read_by(kind):
            group = classification.grouping_for(classification.grouping_of(role))
            assert group is not None, role.value
            assert kind in group.opens, (
                f"{kind.value} sums accounts confirmed as {role.value}, which sits in the "
                f"{group.key} group - and that group does not say it opens {kind.value}"
            )

    def test_no_group_claims_a_comparison_that_reads_none_of_its_roles(self):
        """The other direction. A group promising a comparison it cannot unlock
        tells an auditor their work will make something run, and it will not."""
        for group in classification.GROUPINGS:
            for kind in group.opens:
                read = _roles_read_by(kind)
                assert read & group.roles, (
                    f"the {group.key} group says it opens {kind.value}, which reads none of "
                    f"the roles it holds"
                )

    def test_every_comparison_against_the_books_is_opened_by_some_group(self):
        """A comparison no group opens is one nothing on the screen leads to."""
        promised = {kind for group in classification.GROUPINGS for kind in group.opens}
        assert set(BOOKS) <= promised, [k.value for k in set(BOOKS) - promised]


class TestTheGateReadsTheSameTable:
    """And now the table is load-bearing twice.

    ``classification.roles_for`` turns it into what a comparison waits on: the
    gate asks whether any account has been confirmed as something this
    comparison reads, rather than whether the whole chart is settled. Which means
    a role the gate's set leaves out is a role an auditor can confirm without the
    comparison noticing - the same defect as a group that does not name what it
    opens, arriving one layer down.
    """

    @pytest.mark.parametrize("kind", BOOKS, ids=lambda k: k.value)
    def test_every_role_the_builder_reads_is_one_the_gate_accepts(self, kind):
        missing = _roles_read_by(kind) - classification.roles_for(kind)
        assert not missing, (
            f"{kind.value} sums accounts confirmed as "
            f"{sorted(role.value for role in missing)}, and confirming one of those would not "
            f"satisfy its gate - so the comparison would decline over accounts it had"
        )

    @pytest.mark.parametrize("kind", BOOKS, ids=lambda k: k.value)
    def test_and_the_gate_has_a_set_at_all(self, kind):
        """An empty set makes ``reads_anything`` false forever: the comparison
        would decline on every case, including a fully classified chart, and the
        sentence it declined with would name accounts the auditor had settled."""
        assert classification.roles_for(kind), kind.value


class TestTheTableCoversTheTaxonomy:
    def test_every_role_lands_in_exactly_one_group(self):
        """A role in two groups is an account that appears twice and can be
        confirmed one way in one place and another way in the other."""
        seen: dict[AccountRole, list[str]] = {}
        for group in classification.GROUPINGS:
            for role in group.roles:
                seen.setdefault(role, []).append(group.key)
        assert {role.value: keys for role, keys in seen.items() if len(keys) > 1} == {}

    def test_and_a_role_no_group_names_is_settled_rather_than_unplaced(self):
        """A payable, a loan, an equity balance: classified, and nothing compares
        against them. Filing them with the accounts nobody could place would
        report work that was done as work that was not."""
        for spec in ROLES:
            if spec.role is AccountRole.UNCLASSIFIED:
                continue
            key = classification.grouping_of(spec.role)
            assert key != classification.UNPLACED, spec.value
            group = classification.grouping_for(key)
            assert group is not None
            if spec.role not in group.roles:
                assert key == classification.NOT_COMPARED

    def test_could_not_place_it_is_the_one_role_that_is_unplaced(self):
        assert classification.grouping_of(AccountRole.UNCLASSIFIED) == classification.UNPLACED

    def test_a_child_is_grouped_with_its_parent(self):
        """Otherwise confirming the receivables group settles some receivables and
        a comparison reading all of them still declines, over a screen that shows
        the group as done."""
        for spec in ROLES:
            if spec.parent is not None:
                assert classification.grouping_of(spec.role) == classification.grouping_of(spec.parent)


class TestNothingUnplacedIsFiledAsSettled:
    """The agreement between the grouping and the role.

    ``role_of`` decides what a reading proposes and ``regroup`` decides where its
    rows go. Two functions over the same readings, and if they disagree the screen
    shows a group of accounts as settled while every figure computed from them
    reports them as unclassified - or the reverse, which is worse.
    """

    @pytest.mark.parametrize(
        "key",
        [
            reading_groups.ENGAGED_UNPLACED,
            reading_groups.ENGAGED,
            reading_groups.ORDINARY,
            reading_groups.RESCUED,
        ],
    )
    def test_a_key_that_is_not_an_answer_about_an_account_is_unplaced(self, key):
        """Three of these are headings written for a question about purchases, and
        two of those - "ordinary business input", "reached by the criteria, but an
        exception applies" - read as settled. The fourth is Article 50's key for a
        limb nobody established, on a question that has nothing to do with Article
        50."""
        assert classification.regroup(key) == classification.UNPLACED

    @pytest.mark.parametrize("key", [reading_groups.UNCLEAR, reading_groups.UNREAD])
    def test_read_and_undecidable_is_not_the_same_as_never_read(self, key):
        """Both are accounts no figure was summed from, and both are unsettled.
        They are kept apart because they are different work: one is an account
        somebody has to look at, the other is an account nothing has looked at."""
        assert classification.regroup(key) == key
        assert reading_groups.kind_of(key) is reading_groups.Kind.UNSETTLED

    def test_no_grouping_a_comparison_depends_on_can_be_reached_without_a_role(self):
        """The invariant behind the two above. Every key that lands in a group
        some comparison opens came from a role, so an account in such a group is an
        account somebody named."""
        keys = {
            reading_groups.ENGAGED_UNPLACED,
            reading_groups.ENGAGED,
            reading_groups.ORDINARY,
            reading_groups.RESCUED,
            reading_groups.UNCLEAR,
            reading_groups.UNREAD,
        }
        opens = {group.key for group in classification.GROUPINGS if group.opens}
        assert {classification.regroup(key) for key in keys} & opens == set()


class TestTheGroupsSayWhatTheyAre:
    def test_each_carries_the_kind_that_decides_where_it_sits(self):
        """Ranked worst first. The groups a comparison waits on come before the
        ones nothing waits on, and the accounts nobody placed come between them -
        because that is the order the work has to be done in."""
        kinds = {group.key: group.kind for group in classification.GROUPINGS}
        assert kinds[classification.UNPLACED] is reading_groups.Kind.UNSETTLED
        assert kinds[classification.NOT_COMPARED] is reading_groups.Kind.ORDINARY
        assert all(
            kinds[group.key] is reading_groups.Kind.ENGAGED
            for group in classification.GROUPINGS
            if group.opens
        )

    def test_a_group_that_opens_nothing_says_why_it_matters(self):
        """Two of them open no comparison, and a heading with a count beside it and
        no reason is a heading an auditor cannot act on. Restricted expenditure is
        where the Article 50 question starts; what a business gave away is a
        question about the output side."""
        for group in classification.GROUPINGS:
            if not group.opens:
                assert group.note, group.key

    def test_the_kinds_and_labels_are_what_the_grouper_is_handed(self):
        """`reading_groups` cannot derive either for a key it never produced: an
        unknown key falls through to being read as a declared exclusion, which
        files it with the settled rows."""
        for group in classification.GROUPINGS:
            assert classification.KINDS[group.key] is group.kind
            shown = reading_groups.label_for(
                group.key, classification.ACCOUNT_ROLE_QUESTION, classification.LABELS
            )
            assert shown == group.label

    def test_no_group_is_keyed_on_a_role(self):
        """A decision filed under a role would have to move the day a role joins
        the group, and a moved key orphans every decision stored under the old
        one."""
        roles = {spec.value for spec in ROLES}
        assert {group.key for group in classification.GROUPINGS} & roles == set()
