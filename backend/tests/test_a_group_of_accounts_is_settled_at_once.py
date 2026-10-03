"""Approving a group of accounts, and what that writes.

The reading half is settled elsewhere: a question whose limbs are the taxonomy,
grouped into the comparisons that read them. This is the act the grouping exists
for - an auditor confirming twenty accounts in one decision instead of twenty.

Two things it must not do, and each is a way for a bulk action to be worse than
no bulk action:

**It must not take the group's heading as the answer.** A group is several roles -
the VAT control accounts are six - and confirming them all as "the VAT control
accounts" would put an input tax account into the output population. The role
comes from each account's own reading.

**It must not silently approve nothing.** A group of accounts nobody could place
has no role to confirm, and a button over it that returned success would read as
work done. It is refused, with the reason.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.investigation import classification, classification_service, receipts
from app.investigation.account_roles import confirmed_roles
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import Dataset, LedgerAccount, ReceiptReading
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
QUESTION = classification.ACCOUNT_ROLE_QUESTION_KEY

#: Six accounts across four groups: two revenue, two VAT control, one receivable
#: nobody could place, and one payable no comparison reads.
CHART: list[tuple[str, str, str]] = [
    ("4000", "إيرادات مبيعات داخلية", AccountRole.REVENUE_TRADING.value),
    ("4900", "إيرادات أخرى", AccountRole.REVENUE_OTHER.value),
    ("2100", "ضريبة القيمة المضافة - المخرجات", AccountRole.VAT_OUTPUT.value),
    ("1150", "ضريبة القيمة المضافة - المدخلات", AccountRole.VAT_INPUT.value),
    ("1900", "ص ل و", ""),
    ("2200", "دائنون تجاريون", AccountRole.PAYABLES.value),
]


async def _case(session, number: str) -> AuditCase:
    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.sa",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="A chart of accounts settled a group at a time",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _with_chart(session, case: AuditCase) -> Dataset:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.TRIAL_BALANCE,
        filename="tb.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=DatasetKind.TRIAL_BALANCE,
        checksum=document.sha256,
        is_current=True,
        parse_status=ParseStatus.PARSED,
    )
    session.add(dataset)
    await session.flush()
    session.add_all(
        [
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=index + 1,
                gl_account_code=code,
                account_name=name,
                period_debit=Decimal("1000.00"),
                period_credit=Decimal("0.00"),
            )
            for index, (code, name, _) in enumerate(CHART)
        ]
    )
    await session.flush()
    return dataset


async def _read(session, case: AuditCase) -> None:
    """A reading for each account, as a round would have left them: unconfirmed.

    Written directly rather than through a model, because what is under test is
    what an auditor's approval does with readings - not how they were produced.
    """
    for code, name, role in CHART:
        session.add(
            ReceiptReading(
                taxpayer_id=case.taxpayer_id,
                question=QUESTION,
                fingerprint=receipts.fingerprint(f"{code} - {name}"),
                wording=f"{code} - {name}",
                label=Label.ENGAGES if role else Label.UNCLEAR,
                reason="read from the code and the name",
                engaged_under=role,
            )
        )
    await session.flush()


async def _groups(session, case: AuditCase) -> dict:
    return {g.key: g for g in await classification_service.groups(session, case.id)}


@pytest.mark.asyncio
class TestTheChartIsGroupedByWhatReadsIt:
    async def test_each_account_lands_under_the_comparison_that_reads_it(self, session):
        case = await _case(session, "VAT-2026-20001")
        await _with_chart(session, case)
        await _read(session, case)

        groups = await _groups(session, case)
        assert {key: group.total for key, group in groups.items()} == {
            classification.REVENUE: 2,
            classification.VAT_CONTROL: 2,
            classification.NOT_COMPARED: 1,
            "UNCLEAR": 1,
        }

    async def test_an_account_nobody_could_place_is_not_filed_as_settled(self, session):
        """The account named ص ل و, which is three letters and says nothing. It is
        neither revenue nor a payable, and putting it under either would be a
        figure summed from an account nobody read."""
        case = await _case(session, "VAT-2026-20002")
        await _with_chart(session, case)
        await _read(session, case)

        groups = await _groups(session, case)
        assert [m.reference for m in groups["UNCLEAR"].members] == ["1900"]
        assert classification.NOT_COMPARED in groups
        assert [m.reference for m in groups[classification.NOT_COMPARED].members] == ["2200"]


@pytest.mark.asyncio
class TestApprovingOneGroup:
    async def test_it_confirms_each_account_at_the_role_its_own_reading_names(self, session):
        """The VAT control group holds an output account and an input one, and the
        heading names neither. Confirming them as the group would put the input
        tax into the population the output tax is summed from."""
        case = await _case(session, "VAT-2026-20003")
        await _with_chart(session, case)
        await _read(session, case)

        done = await classification_service.approve(
            session, case.id, classification.VAT_CONTROL, by="Auditor"
        )
        assert done.confirmed == 2

        settled = await confirmed_roles(session, case.id)
        assert settled == {"2100": AccountRole.VAT_OUTPUT, "1150": AccountRole.VAT_INPUT}

    async def test_it_settles_that_group_and_leaves_the_others_alone(self, session):
        """A bulk action over one population, not over the screen. An auditor who
        approves the revenue accounts has said nothing about the tax accounts."""
        case = await _case(session, "VAT-2026-20004")
        await _with_chart(session, case)
        await _read(session, case)

        await classification_service.approve(session, case.id, classification.REVENUE, by="Auditor")
        settled = await confirmed_roles(session, case.id)
        assert set(settled) == {"4000", "4900"}

    async def test_the_readings_under_it_are_agreed_too(self, session):
        """Both halves, because both are read. A rule reads the confirmed role; the
        reading store is what stops the same wording being answered twice."""
        case = await _case(session, "VAT-2026-20005")
        await _with_chart(session, case)
        await _read(session, case)

        done = await classification_service.approve(session, case.id, classification.REVENUE, by="Auditor")
        assert done.agreed == 2

        held = await receipts.held_for(session, case.taxpayer_id, QUESTION)
        agreed = {read.wording for read in held.readings.values() if read.confirmed}
        assert agreed == {"4000 - إيرادات مبيعات داخلية", "4900 - إيرادات أخرى"}

    async def test_approving_twice_confirms_nothing_the_second_time(self, session):
        """Cheap to call again, and honest about it: a second approval reports that
        it changed nothing rather than reporting the group's size again."""
        case = await _case(session, "VAT-2026-20006")
        await _with_chart(session, case)
        await _read(session, case)

        await classification_service.approve(session, case.id, classification.REVENUE, by="Auditor")
        again = await classification_service.approve(session, case.id, classification.REVENUE, by="Auditor")
        assert again.agreed == 0

    async def test_a_group_of_accounts_nobody_placed_is_refused_with_its_reason(self, session):
        """Not approved as nothing. A button that returns success over a group it
        could not settle reads as work done, and the accounts stay unclassified
        while the screen says otherwise."""
        case = await _case(session, "VAT-2026-20007")
        await _with_chart(session, case)
        await _read(session, case)

        with pytest.raises(ValueError, match="no role to confirm"):
            await classification_service.approve(session, case.id, "UNCLEAR", by="Auditor")
        assert await confirmed_roles(session, case.id) == {}

    async def test_a_group_that_is_not_on_this_chart_is_not_found(self, session):
        case = await _case(session, "VAT-2026-20008")
        await _with_chart(session, case)
        await _read(session, case)

        with pytest.raises(LookupError):
            await classification_service.approve(
                session, case.id, classification.CUSTOMER_BALANCES, by="Auditor"
            )

    async def test_an_account_the_file_left_unnumbered_is_counted_not_confirmed(self, session):
        """The role is stored against the code, so a blank one would collide with
        every other unnumbered account. Counted as unplaced rather than dropped:
        the auditor has to be able to see the approval did not cover it."""
        case = await _case(session, "VAT-2026-20009")
        dataset = await _with_chart(session, case)
        session.add(
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=99,
                gl_account_code=None,
                account_name="إيرادات مبيعات داخلية",
                period_debit=Decimal("500.00"),
                period_credit=Decimal("0.00"),
            )
        )
        await _read(session, case)
        session.add(
            ReceiptReading(
                taxpayer_id=case.taxpayer_id,
                question=QUESTION,
                fingerprint=receipts.fingerprint("إيرادات مبيعات داخلية"),
                wording="إيرادات مبيعات داخلية",
                label=Label.ENGAGES,
                reason="a revenue account with no code",
                engaged_under=AccountRole.REVENUE_TRADING.value,
            )
        )
        await session.flush()

        done = await classification_service.approve(session, case.id, classification.REVENUE, by="Auditor")
        assert done.unplaced == 1
        assert set(await confirmed_roles(session, case.id)) == {"4000", "4900"}


@pytest.mark.asyncio
class TestTheRouteBehindIt:
    async def test_a_group_is_approved_over_the_api(self, client, session):
        case = await _case(session, "VAT-2026-20010")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        response = await client.post(
            f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}"
            f"/groups/{classification.VAT_CONTROL}/approve"
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["confirmed"] == 2
        assert body["agreed"] == 2
        assert body["group"] == classification.VAT_CONTROL

    async def test_the_classification_card_is_served_by_the_readings_routes(self, client, session):
        """It is not a rule, and it is worked through the same routes, because a
        card with its own set of endpoints is a second pipeline to keep in step."""
        case = await _case(session, "VAT-2026-20011")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        groups = await client.get(f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}/groups")
        assert groups.status_code == 200, groups.text
        body = groups.json()
        assert body["rule"] == "TB"
        assert {g["key"] for g in body["groups"]} >= {
            classification.REVENUE,
            classification.VAT_CONTROL,
        }

    async def test_it_offers_no_group_decision(self, client, session):
        """A classification is not an allegation about the taxpayer. Confirming a
        finding over a group of revenue accounts would be a finding about the
        chart."""
        case = await _case(session, "VAT-2026-20012")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        body = (await client.get(f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}/groups")).json()
        assert body["decisions"] == []

    async def test_a_rule_that_is_settled_by_decision_cannot_be_approved_in_bulk(self, client, case_id):
        """The other direction. Approving a group means confirming the role each
        account's reading names, and rule 15's readings name limbs of an article -
        there is nothing to confirm a role for."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/readings/15/PR-BLK/groups/ENGAGED/approve"
        )
        assert response.status_code == 404
        assert "approving a group" in response.json()["detail"]


@pytest.mark.asyncio
class TestTheBoxOnTheReadingsTab:
    """Beside the five rules, in their frame, and not among them.

    An auditor arrives at the Readings tab to settle judgements. The chart of
    accounts is the largest of them and the one the other five wait on, so it
    belongs here rather than under Received documents beside the file uploads -
    which is where it was, and where sixty-seven readings of a different question
    went unmade for the same reason.

    What it must not do is arrive dressed as a rule. The schedule is a
    transcription of an approved document holding twenty-seven rules; a card
    served among them picks up a rule number in every place that cites one, and
    the platform would be citing rule TB.
    """

    async def test_it_arrives_in_its_own_field(self, client, session):
        case = await _case(session, "VAT-2026-20013")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        body = (await client.get(f"/api/cases/{case.id}/investigation/readings")).json()
        assert body["classification"] is not None
        assert body["classification"]["number"] == "TB"
        assert [rule["number"] for rule in body["rules"]] == ["15", "16", "22", "24", "26"]

    async def test_it_carries_no_article_and_no_instrument(self, client, session):
        """Which is what says on the screen whose words these are. An issue is
        allowed to have no regulatory basis; it is not allowed to have one nobody
        wrote."""
        case = await _case(session, "VAT-2026-20014")
        await _with_chart(session, case)
        await session.commit()

        card = (await client.get(f"/api/cases/{case.id}/investigation/readings")).json()["classification"]
        assert card["article"] == ""
        assert card["instrument"] == ""
        assert card["rule_text"]
        assert card["action"]

    async def test_it_counts_what_is_outstanding_like_any_other_card(self, client, session):
        """Six accounts, five distinct namings nobody has agreed. The tab's
        standing line adds the card's outstanding count to the rules', because a
        chart nobody has classified is the largest thing waiting on the auditor
        and a count that left it out would say the case was nearly done."""
        case = await _case(session, "VAT-2026-20015")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        card = (await client.get(f"/api/cases/{case.id}/investigation/readings")).json()["classification"]
        question = card["questions"][0]
        assert question["available"] is True
        assert question["awaiting"] == len(CHART)
        assert question["settled"] == 0

    async def test_a_case_with_no_trial_balance_says_so_rather_than_vanishing(self, client, session):
        """Shown, not hidden. "No trial balance is attached" is something an
        auditor can act on; a card quietly absent is a coverage claim nobody can
        check - and five comparisons declining with no visible cause."""
        case = await _case(session, "VAT-2026-20016")
        await session.commit()

        card = (await client.get(f"/api/cases/{case.id}/investigation/readings")).json()["classification"]
        assert card["questions"][0]["available"] is False
        assert "trial balance" in card["questions"][0]["unavailable_reason"].lower()

    async def test_the_groups_say_which_can_be_approved(self, client, session):
        """The flag the screen draws its one button from. Not the same set as the
        decidable ones: the accounts no comparison reads are approvable and not
        decidable, and the ones nobody could place are neither."""
        case = await _case(session, "VAT-2026-20017")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        body = (await client.get(f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}/groups")).json()
        approvable = {g["key"] for g in body["groups"] if g["approvable"]}
        assert approvable == {
            classification.REVENUE,
            classification.VAT_CONTROL,
            classification.NOT_COMPARED,
        }
        assert all(not g["approvable"] for g in body["groups"] if g["kind"] == "UNSETTLED")

    async def test_a_rules_groups_are_never_approvable(self, client, case_id):
        """The other direction. Rule 15's readings name limbs of an article, and
        there is no role in them to confirm - so the button must not draw."""
        body = (await client.get(f"/api/cases/{case_id}/investigation/readings/15/PR-BLK/groups")).json()
        assert all(not group["approvable"] for group in body["groups"])

    async def test_four_routes_describe_the_same_group_the_same_way(self, client, session):
        """The flag is derived once, because four routes return a group.

        Taking one row out of a group answers with the groups as they now stand,
        and a flag computed in one route and defaulted in the other three would
        make the approve button vanish the moment an auditor excluded a row - which
        reads as something they did having settled the group.
        """
        case = await _case(session, "VAT-2026-20018")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        base = f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}"
        listed = (await client.get(f"{base}/groups")).json()["groups"]
        revenue = next(g for g in listed if g["key"] == classification.REVENUE)
        row = revenue["members"][0]["row_id"]

        after = await client.post(
            f"{base}/rows/{row}/override",
            json={"action": "EXCLUDE", "reason": "Asked the taxpayer about this one."},
        )
        assert after.status_code == 200, after.text
        again = next(g for g in after.json()["groups"] if g["key"] == classification.REVENUE)
        assert again["approvable"] is True
        assert again["excluded"] == 1


@pytest.mark.asyncio
class TestAskingForTheReading:
    """The read route, on the card that is not a rule.

    It matters that this reports rather than draws nothing, for the same reason it
    mattered on the purchase register: a chart nobody has classified and a chart a
    model could not be reached about produce the same empty screen, and only one of
    them is somebody's gateway to fix.
    """

    async def test_it_says_what_came_of_the_attempt(self, client, session):
        from app.investigation.reading_service import Outcome

        case = await _case(session, "VAT-2026-20019")
        await _with_chart(session, case)
        await session.commit()

        response = await client.post(f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}/read")
        assert response.status_code == 200, response.text
        run = response.json()["reading"]
        assert run["outcome"] in {outcome.value for outcome in Outcome}
        if run["outcome"] != Outcome.READ.value:
            assert run["reason"], f"{run['outcome']} said nothing about itself"

    async def test_a_case_with_no_trial_balance_has_nothing_to_read_rather_than_no_model(
        self, client, session
    ):
        """Sending an operator to check a gateway over a document nobody uploaded
        wastes the one thing the named outcomes exist to save."""
        from app.investigation.reading_service import Outcome

        case = await _case(session, "VAT-2026-20020")
        await session.commit()

        run = (await client.post(f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}/read")).json()[
            "reading"
        ]
        assert run["outcome"] == Outcome.NOTHING_TO_READ.value
        assert "trial balance" in run["reason"].lower()
        assert run["read"] == 0

    async def test_a_chart_already_read_is_not_read_again(self, client, session):
        """The screen asks on every open. A hundred and nineteen accounts read once
        stay read, which is the whole reason the store is keyed by wording."""
        from app.investigation.reading_service import Outcome

        case = await _case(session, "VAT-2026-20021")
        await _with_chart(session, case)
        await _read(session, case)
        await session.commit()

        run = (await client.post(f"/api/cases/{case.id}/investigation/readings/TB/{QUESTION}/read")).json()[
            "reading"
        ]
        assert run["outcome"] == Outcome.NOTHING_OUTSTANDING.value
        assert run["read"] == 0


class TestNamingARoleInstead:
    """The third thing an auditor can do, and the only screen that could do it.

    The card's three answers answer what the model was asked - yes, no, could
    not tell - and none of them says "it is actually trade payables". That is a
    different answer to the question the chart asks, and it arrives as the
    auditor naming the role, which is what the account-by-account control is
    for.

    It wrote one of the two writes approving a group does. The role went where
    every rule reads it, so no figure was ever wrong; the reading it answers was
    left outstanding, and every count of what is waiting - the card, the section
    chip, the tab badge, the pre-flight that says what a round needs - is taken
    from the readings. So an auditor could settle the whole chart and watch all
    four go on asking for it, with nothing on that screen able to clear them.
    """

    async def test_naming_a_role_writes_where_the_rules_read_it(self, session):
        case = await _case(session, "VAT-2026-20031")
        await _with_chart(session, case)
        await _read(session, case)

        settled = await classification_service.name_roles(
            session, case.id, {"1900": AccountRole.RECEIVABLES_DOMESTIC.value}, by="A. Officer"
        )

        assert settled == 1
        assert (await confirmed_roles(session, case.id))["1900"] == AccountRole.RECEIVABLES_DOMESTIC

    async def test_and_agrees_the_reading_it_is_an_answer_to(self, session):
        """The half that was missing. Without it the account is settled for the
        rules and outstanding for every screen that counts."""
        case = await _case(session, "VAT-2026-20032")
        await _with_chart(session, case)
        await _read(session, case)

        await classification_service.name_roles(
            session, case.id, {"1900": AccountRole.RECEIVABLES_DOMESTIC.value}, by="A. Officer"
        )

        held = await receipts.held_for(session, case.taxpayer_id, QUESTION)
        read = held.readings[receipts.fingerprint("1900 - ص ل و")]
        assert read.confirmed
        # Recorded as the auditor's, because a role they chose is theirs whether
        # or not it is the one the model proposed.
        # And it carries the role the auditor named, not the one nobody could.
        assert read.engaged_under == AccountRole.RECEIVABLES_DOMESTIC.value
        assert classification.role_of(read) is AccountRole.RECEIVABLES_DOMESTIC

    async def test_the_queue_it_was_holding_up_actually_empties(self, session):
        """The point of the whole thing, measured the way the screens measure
        it: through the count every one of them reads."""
        from app.investigation import reading_service
        from app.investigation.classification import ACCOUNT_ROLE_QUESTION
        from app.investigation.populations import LEDGER_ACCOUNTS

        case = await _case(session, "VAT-2026-20033")
        await _with_chart(session, case)
        await _read(session, case)

        before = await reading_service.pending(session, case.id, ACCOUNT_ROLE_QUESTION, LEDGER_ACCOUNTS)
        await classification_service.name_roles(
            session,
            case.id,
            {code: role for code, _, role in CHART if role},
            by="A. Officer",
        )
        after = await reading_service.pending(session, case.id, ACCOUNT_ROLE_QUESTION, LEDGER_ACCOUNTS)

        assert before == len(CHART)
        assert after == 1  # the one nobody could place, which is still a question

    async def test_an_account_nothing_read_is_still_settled_by_naming_it(self, session):
        """A chart an auditor classified before any model saw it would otherwise
        have the roles and none of the readings, and the queue would stay full
        of accounts that are settled."""
        case = await _case(session, "VAT-2026-20034")
        await _with_chart(session, case)

        await classification_service.name_roles(
            session, case.id, {"2200": AccountRole.PAYABLES.value}, by="A. Officer"
        )

        held = await receipts.held_for(session, case.taxpayer_id, QUESTION)
        read = held.readings[receipts.fingerprint("2200 - دائنون تجاريون")]
        assert read.confirmed
        assert read.engaged_under == AccountRole.PAYABLES.value

    async def test_a_role_nobody_could_name_is_recorded_as_that(self, session):
        """UNCLASSIFIED is the taxonomy's own name for an account nobody could
        place, not a failure to answer - so the reading says could-not-tell and
        carries no role, rather than engaging under an empty one."""
        case = await _case(session, "VAT-2026-20035")
        await _with_chart(session, case)
        await _read(session, case)

        await classification_service.name_roles(
            session, case.id, {"1900": AccountRole.UNCLASSIFIED.value}, by="A. Officer"
        )

        held = await receipts.held_for(session, case.taxpayer_id, QUESTION)
        read = held.readings[receipts.fingerprint("1900 - ص ل و")]
        assert read.label == Label.UNCLEAR.value
        assert read.engaged_under == ""
