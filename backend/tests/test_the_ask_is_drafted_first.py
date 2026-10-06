"""An empty box, on a screen already holding everything the request needed.

Pressing "Ask the taxpayer" opened a textarea with a placeholder in it. Directly
above that box the panel was printing the finding's headline, one transaction
written out in full, what would resolve the matter in the rulebook's own words,
which documents would answer it, and how many rows it reached. On a case with
forty issues that is forty requests composed from nothing, with the material for
each one a centimetre above the cursor.

It was the same on every surface, including the investigation screen. That one
seeds the *document kind* from a recommendation and leaves the question empty
exactly as the others do; what it drafts is the letter at review-complete, which
is a later step and a different thing.

So the box opens written, and the split is the one this codebase uses
everywhere: structure in Python, prose in the model, and the model may not add
facts. The shape of an evidence request is deterministic - what was found, how
many rows, what is wanted, which document carries it - and that is composed from
the rulebook's own remediation text. Whether it reads like a letter is not, and
a model rewrites it where one is reachable. The rewrite is rejected if it
introduces a figure the draft did not carry, because this text goes to a
taxpayer under a statutory process and a number they are asked to account for on
no evidence is the worst thing this platform could produce.
"""

from __future__ import annotations

import json

from app.ai.drafting import _keeps_the_facts, polish_ask
from app.domain.documents import DocumentKind
from app.investigation.ask_drafting import RULE_TEXT, SUBJECT_ONLY, Material, compose
from app.investigation.schemas import AskKind
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult

#: One real finding, as the panel prints it. Kept verbatim from the screen that
#: prompted this so the drafted sentence can be read against what an auditor saw.
HEADLINE = (
    "Purchase 10006060 from Supplier 13 claims SAR 399.53 of input VAT, but the "
    "supplier's VAT number is shown as '30135'"
)
REMEDIATION = (
    "Obtain the supplier's tax invoice showing a valid VAT registration number. If none "
    "exists, the input VAT has to be disallowed - deduction rests on holding a valid tax invoice."
)


class Scripted(LLMAdapter):
    name = "scripted"

    def __init__(self, question: str) -> None:
        self._question = question
        self.calls = 0

    async def complete(self, request) -> CompletionResult:
        self.calls += 1
        return CompletionResult(text=json.dumps({"question": self._question}), model="scripted")

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover
        raise AssertionError


def _service(adapter: LLMAdapter) -> LLMService:
    return LLMService(
        LLMSettings(llm_target="echo", llm_default_model="m", llm_capabilities="json_output"),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )


class TestTheDraftIsBuiltFromTheRule:
    def test_a_question_states_what_was_found_and_what_is_wanted(self):
        drafted = compose(
            Material(
                subject=HEADLINE,
                ask_kind=AskKind.INFORMATION,
                remediation=REMEDIATION,
                count=64,
            )
        )

        assert drafted.basis == RULE_TEXT
        assert not drafted.opener_only
        assert HEADLINE in drafted.question
        assert "This affects 64 transactions" in drafted.question
        assert "tax invoice showing a valid VAT registration number" in drafted.question

    def test_the_consequence_is_left_out(self):
        """Remediation is written for an auditor and carries the decision too -
        "if none exists, the input VAT has to be disallowed". That is the
        auditor's to make after the reply, and putting it to a taxpayer turns a
        question into a determination."""
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=64))

        assert "disallowed" not in drafted.question

    def test_the_auditors_imperative_becomes_the_taxpayers_half_of_it(self):
        """ "Obtain the supplier's tax invoice" is the auditor's action. The
        request asks the taxpayer to provide the same thing."""
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION))

        assert "Please provide the supplier's tax invoice" in drafted.question
        assert "Obtain" not in drafted.question

    def test_case_is_not_flattened(self):
        """The first cut lower-cased the headline to fold it into a clause, and
        "SAR 399.53 of input VAT" became "sar 399.53 of input vat" - in a letter
        to a taxpayer, from a tax authority."""
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=64))

        assert "SAR 399.53" in drafted.question
        assert "input VAT" in drafted.question

    def test_nothing_ends_in_a_doubled_full_stop(self):
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=64))

        assert ".." not in drafted.question

    def test_a_document_ask_does_not_repeat_the_document_name(self):
        """The letter prints the document's own name as the heading above this
        line, so naming it again here reads as a stutter."""
        drafted = compose(
            Material(
                subject="The supplier's VAT number is not in a valid form",
                ask_kind=AskKind.DOCUMENT,
                remediation=REMEDIATION,
                count=64,
                document_kind=DocumentKind.PURCHASE_REGISTER,
            )
        )

        assert "For the 64 transactions identified" in drafted.question
        assert drafted.basis == RULE_TEXT

    def test_a_single_row_is_not_pluralised(self):
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=1))

        assert "1 transaction." in drafted.question or "1 transaction " in drafted.question
        assert "1 transactions" not in drafted.question

    def test_a_large_count_is_grouped(self):
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=12456))

        assert "12,456 transactions" in drafted.question


class TestASurfaceWithNoRuleTextStillFillsTheBox:
    def test_an_opener_names_the_subject(self):
        """A reconciliation that would not close and a reading awaiting
        agreement have no remediation written for them. Leaving those empty
        would mean the feature worked on the screen that prompted it and
        nowhere else."""
        drafted = compose(Material(subject="Sales reconciliation - declared against reconstructed"))

        assert drafted.basis == SUBJECT_ONLY
        assert drafted.opener_only
        assert "Sales reconciliation" in drafted.question
        assert "Please explain the position" in drafted.question

    def test_it_says_it_is_only_an_opener(self):
        """So the screen can say so. A starting line presented as the platform's
        own account of the matter is one somebody sends unedited."""
        assert compose(Material(subject="Anything at all")).opener_only

    def test_a_draft_from_the_rule_is_not_an_opener(self):
        assert not compose(Material(subject=HEADLINE, remediation=REMEDIATION)).opener_only

    def test_nothing_on_screen_produces_nothing_rather_than_a_template(self):
        """A sentence with a hole where a subject should be is worse than an
        empty box, because it looks finished."""
        drafted = compose(Material(subject="   "))

        assert drafted.question == ""


class TestTheModelMayRewriteAndMayNotAdd:
    async def test_a_faithful_rewrite_is_preferred(self):
        adapter = Scripted(
            "Our review of the purchase register identified 64 transactions where the "
            "supplier's VAT registration number is not in a valid form. Please provide the "
            "supplier's tax invoices showing a valid registration number, or explain the position."
        )
        polished = await polish_ask(
            _service(adapter),
            case_number="VAT-1",
            ask_kind="an explanation",
            subject=HEADLINE,
            draft="Something plainer, carrying 64 transactions.",
        )

        assert "Our review of the purchase register" in polished
        assert adapter.calls == 1

    async def test_a_rewrite_that_invented_a_figure_is_refused(self):
        """The one failure that matters. A taxpayer asked to account for SAR
        900,000 the case never computed is a letter the authority withdraws."""
        draft = "We identified 64 transactions. Please provide the supplier's tax invoices."
        invented = "We identified 64 transactions totalling SAR 900,000.00. Please provide them."
        polished = await polish_ask(
            _service(Scripted(invented)),
            case_number="VAT-1",
            ask_kind="an explanation",
            subject=HEADLINE,
            draft=draft,
        )

        assert polished == draft

    async def test_no_model_leaves_the_draft_standing(self):
        """Which is the whole reason the draft is composed first. A deployment
        with no model gets a plainer sentence, not an empty box."""

        class Dead(LLMAdapter):
            name = "dead"

            async def complete(self, request):
                raise RuntimeError("nothing is listening")

            async def embed(self, request):  # pragma: no cover
                raise AssertionError

        draft = "We identified 64 transactions. Please provide the supplier's tax invoices."
        assert (
            await polish_ask(
                _service(Dead()), case_number="VAT-1", ask_kind="an explanation", subject="", draft=draft
            )
            == draft
        )

    async def test_an_empty_rewrite_leaves_the_draft_standing(self):
        draft = "We identified 64 transactions."
        assert (
            await polish_ask(
                _service(Scripted("   ")),
                case_number="VAT-1",
                ask_kind="an explanation",
                subject="",
                draft=draft,
            )
            == draft
        )

    async def test_nothing_is_asked_of_a_model_when_there_is_no_draft(self):
        adapter = Scripted("anything")
        await polish_ask(
            _service(adapter), case_number="VAT-1", ask_kind="an explanation", subject="", draft=""
        )

        assert adapter.calls == 0

    def test_a_figure_the_draft_carries_may_be_rewritten_around(self):
        assert _keeps_the_facts(
            "We identified 64 transactions, SAR 225,127.46.",
            "Our review found SAR 225,127.46 across 64 transactions.",
        ).clean

    def test_internal_vocabulary_is_refused_the_same_way(self):
        """It blocks here rather than being recorded, as in the letter: this is
        text a taxpayer reads, not a note about our own template."""
        assert not _keeps_the_facts(
            "Please provide the supplier's tax invoices.",
            "This is a critical audit flag raised against our hypothesis.",
        ).clean


class TestTheEndpoint:
    async def test_it_drafts_without_storing_anything(self, client, case_id):
        """Nothing is recorded until the auditor presses Add. A draft that
        created a request item would put an unedited sentence into the letter of
        anyone who opened the box and changed their mind."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={
                "ask_kind": "INFORMATION",
                "subject": HEADLINE,
                "remediation": REMEDIATION,
                "count": 64,
            },
        )

        assert response.status_code == 200
        body = response.json()
        assert HEADLINE in body["question"]
        assert body["basis"]
        assert body["opener_only"] is False

        status = await client.get(f"/api/cases/{case_id}/investigation/review-status")
        assert status.json()["pending_questions"] == 0

    async def test_a_subject_alone_still_comes_back_with_a_sentence(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={"ask_kind": "INFORMATION", "subject": "Sales reconciliation"},
        )

        body = response.json()
        assert body["opener_only"] is True
        assert "Sales reconciliation" in body["question"]

    async def test_an_unknown_case_is_refused(self, client):
        import uuid

        response = await client.post(
            f"/api/cases/{uuid.uuid4()}/investigation/ask/draft",
            json={"ask_kind": "INFORMATION", "subject": "Anything"},
        )

        assert response.status_code == 404


class TestTheRequestNamesTheRecords:
    """Which invoices, which accounts. The part a taxpayer acts on first.

    The draft said what was found, how much of the file it reached and what
    would settle it, and never once said *which records*. A request reading
    "Revenue in the books. Please explain the position and provide any
    supporting documentation" is one the recipient cannot begin answering: they
    have to come back and ask which revenue, and on a letter carrying eleven of
    these that is eleven phone calls before any work starts.

    The identifiers were in hand the whole time. A consolidated issue has
    carried a sample of the affected records since it was written, and every
    books comparison holds the accounts it drew its figure from - and reported
    only how many there were.

    Carried verbatim, because they are the file's own identifiers. An account
    this platform renamed is an account the taxpayer cannot look up.
    """

    def test_the_accounts_a_comparison_was_drawn_from_are_named(self):
        drafted = compose(
            Material(
                subject="Revenue in the books",
                references=("4000 Domestic sales", "4100 Export sales", "4200 Other income"),
            )
        )

        assert (
            "The records concerned are 4000 Domestic sales, 4100 Export sales and 4200 Other income"
            in drafted.question
        )

    def test_a_register_finding_names_its_invoices(self):
        drafted = compose(
            Material(
                subject=HEADLINE,
                remediation=REMEDIATION,
                count=3,
                references=("PI-1041", "PI-1042", "PI-1043"),
            )
        )

        assert "The records concerned are PI-1041, PI-1042 and PI-1043" in drafted.question
        # And still says what is wanted about them.
        assert "tax invoice showing a valid VAT registration number" in drafted.question

    def test_one_record_is_not_pluralised(self):
        drafted = compose(Material(subject=HEADLINE, count=1, references=("PI-1041",)))

        assert "The record concerned is PI-1041." in drafted.question

    def test_a_long_population_names_a_few_and_says_how_many_more(self):
        """A letter is prose. Twenty invoice numbers in one sentence is a
        sentence nobody reads to the end, and the question is in the next one.

        What makes the cut honest rather than a truncation is the total beside
        it: the taxpayer is told exactly how much they have not been shown.
        """
        drafted = compose(
            Material(subject=HEADLINE, count=78, references=tuple(f"PI-{n}" for n in range(1041, 1061)))
        )

        assert "include PI-1041, PI-1042, PI-1043, PI-1044, PI-1045 and PI-1046" in drafted.question
        assert "and 72 others" in drafted.question
        assert "This affects 78 transactions" in drafted.question

    def test_the_count_wins_over_the_sample_when_it_is_larger(self):
        """The references are a sample and the count is the population. Taking
        the larger is what stops "and N others" understating what was found."""
        drafted = compose(Material(subject=HEADLINE, count=500, references=("PI-1041", "PI-1042")))

        assert "and 498 others" in drafted.question

    def test_and_the_sample_wins_where_no_count_came(self):
        """A reconciliation sends accounts and no row count. Reading the count
        as the population there would say "and -4 others"."""
        drafted = compose(
            Material(
                subject="The output VAT control account",
                references=tuple(f"2{n}00 VAT" for n in range(1, 9)),
            )
        )

        assert "and 2 others" in drafted.question

    def test_a_duplicate_reference_is_named_once(self):
        """Several findings on one account consolidate into one issue, and the
        sample comes back carrying that account once per finding."""
        drafted = compose(Material(subject=HEADLINE, references=("4000 Sales", "4000 Sales", "4100 Exports")))

        assert drafted.question.count("4000 Sales") == 1

    def test_naming_records_is_not_an_opener(self):
        """`opener_only` warns that the platform had nothing but a title. A
        request naming the records has said where to look, which is the half an
        auditor would otherwise have typed."""
        bare = compose(Material(subject="Revenue in the books"))
        named = compose(Material(subject="Revenue in the books", references=("4000 Sales",)))

        assert bare.opener_only is True
        assert named.opener_only is False

    def test_a_surface_with_no_records_still_drafts(self):
        """Three of the six surfaces hold no identifier at all. They get the
        sentence they got before rather than a hole where a clause would be."""
        drafted = compose(Material(subject="Revenue in the books"))

        assert "The records concerned" not in drafted.question
        assert drafted.question.startswith("Revenue in the books.")

    def test_a_document_request_names_them_too(self):
        drafted = compose(
            Material(
                subject=HEADLINE,
                ask_kind=AskKind.DOCUMENT,
                document_kind=DocumentKind.PURCHASE_REGISTER,
                count=2,
                references=("PI-1041", "PI-1042"),
            )
        )

        assert "The records concerned are PI-1041 and PI-1042" in drafted.question


class TestTheModelMayNotTidyTheRecordsAway:
    """The other direction of the guard that was already here.

    It rejected a rewrite that *introduced* a figure, and allowed one that
    removed anything. A polished request that drops the invoice numbers reads
    better than the draft and asks for something nobody can act on, which is
    exactly the request this feature exists to stop being sent.
    """

    def test_a_rewrite_that_drops_a_named_record_is_refused(self):
        draft = "Input VAT with no valid supplier number. The records concerned are PI-1041 and PI-1042."
        polished = "Please explain the input VAT position and provide the supporting invoices."

        report = _keeps_the_facts(draft, polished, ("PI-1041", "PI-1042"))

        assert not report.clean

    def test_a_rewrite_that_keeps_them_is_allowed(self):
        draft = "Input VAT with no valid supplier number. The records concerned are PI-1041 and PI-1042."
        polished = "Please provide the tax invoices for PI-1041 and PI-1042, or explain the position."

        assert _keeps_the_facts(draft, polished, ("PI-1041", "PI-1042")).clean

    def test_a_reference_the_draft_never_named_is_not_demanded(self):
        """The caller hands over a sample of twenty and the draft names six. A
        guard wanting all twenty back would reject every rewrite of a request
        that was never going to list them."""
        draft = (
            "Input VAT with no valid supplier number. The records concerned include PI-1041, and 19 others."
        )
        polished = "Please explain the input VAT on PI-1041 and the 19 others identified."

        assert _keeps_the_facts(draft, polished, tuple(f"PI-{n}" for n in range(1041, 1061))).clean

    async def test_the_draft_stands_where_the_rewrite_loses_them(self):
        """End to end: a model that writes beautifully and drops the records
        gets overruled, and what the auditor sees is the draft."""
        adapter = Scripted("Please explain your revenue position and send anything that supports it.")
        draft = compose(
            Material(subject="Revenue in the books", references=("4000 Domestic sales", "4100 Export sales"))
        )

        written = await polish_ask(
            _service(adapter),
            case_number="VAT-2032-00001",
            ask_kind="an explanation",
            subject="Revenue in the books",
            draft=draft.question,
            names=("4000 Domestic sales", "4100 Export sales"),
        )

        assert adapter.calls == 1
        assert written == draft.question
        assert "4000 Domestic sales" in written


class TestTheEndpointCarriesThem:
    async def test_references_reach_the_drafted_question(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={
                "ask_kind": "INFORMATION",
                "subject": "Revenue in the books",
                "references": ["4000 Domestic sales", "4100 Export sales"],
            },
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert "4000 Domestic sales" in body["question"]
        assert "4100 Export sales" in body["question"]
        assert body["opener_only"] is False

    async def test_a_request_with_none_is_unchanged(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={"ask_kind": "INFORMATION", "subject": "Sales reconciliation"},
        )

        assert "The records concerned" not in response.json()["question"]


class TestTheComparisonHandsOverItsAccounts:
    """Where the identifiers come from on the surface that had none.

    A books comparison reports "Trial balance, 4 revenue account(s), the
    period's movement" - how many, and on what basis. That is what a reader of
    the bridge needs and not what the taxpayer needs, and the four accounts were
    in hand at the moment the figure was drawn.
    """

    def _bridge(self, roles, **rest):
        from decimal import Decimal

        from app.domain.accounts import AccountRole
        from app.rules.registry import LedgerAccountView, LedgerView

        def account(code, name, role):
            return LedgerAccountView(
                row_id=None,
                row_number=2,
                gl_account_code=code,
                account_name=name,
                account_type=None,
                opening_debit=None,
                opening_credit=None,
                period_debit=Decimal("0.00"),
                period_credit=Decimal("250000.00"),
                closing_debit=None,
                closing_credit=None,
                role=role,
            )

        return LedgerView(
            dataset_id=None,
            accounts=[account(code, name, role) for code, name, role in roles],
        ), AccountRole

    def test_a_books_bridge_names_the_accounts_it_drew_on(self):
        from app.domain.accounts import AccountRole
        from app.rules.recon_bridges import _named

        ledger, _ = self._bridge(
            [
                ("4000", "Domestic sales", AccountRole.REVENUE_TRADING),
                ("4100", "Other income", AccountRole.REVENUE_OTHER),
            ]
        )

        named = _named(ledger.accounts)

        assert named == ("4000 Domestic sales", "4100 Other income")

    def test_an_account_is_named_once_however_many_groups_it_is_in(self):
        """The net VAT bridge reads three groups and an account can sit in two
        of them. Named twice, the request would read as though there were more
        accounts than the chart holds."""
        from app.domain.accounts import AccountRole
        from app.rules.recon_bridges import _named

        ledger, _ = self._bridge([("2100", "VAT payable", AccountRole.VAT_PAYABLE)])

        assert _named(ledger.accounts, ledger.accounts) == ("2100 VAT payable",)

    def test_every_books_comparison_hands_them_over(self):
        """Not only the one that prompted this. A comparison drawn from named
        accounts that reports only their count sends the same unanswerable
        request as the one before it."""
        import inspect

        from app.rules import recon_bridges

        source = inspect.getsource(recon_bridges)
        drawn = source.count("_basis(ledger")
        handed = source.count("references=_named") + source.count("references=named")

        # _basis is defined once and called once per books comparison.
        assert handed >= drawn - 1, f"{drawn - 1} comparisons draw on accounts, {handed} name them"


class TestTheSubjectIsSomethingATaxpayerCanRead:
    def test_a_comparison_does_not_lead_with_this_platforms_own_enum(self):
        """It sent `BOOKS_REVENUE - Revenue in the books`. The first half is an
        internal identifier, and a letter under a statutory process that opens
        with one tells the recipient nothing except that nobody read it."""
        import pathlib

        source = pathlib.Path("../frontend/src/components/investigation/ReconciliationTab.tsx").read_text(
            encoding="utf-8"
        )

        assert "subject={`${entry.kind} - ${entry.label}`}" not in source
        assert "subject={entry.label}" in source

    def test_and_it_passes_the_accounts(self):
        import pathlib

        source = pathlib.Path("../frontend/src/components/investigation/ReconciliationTab.tsx").read_text(
            encoding="utf-8"
        )

        assert "references={entry.references}" in source

    def test_a_finding_passes_the_records_it_already_held(self):
        import pathlib

        source = pathlib.Path("../frontend/src/components/investigation/ValidationFindings.tsx").read_text(
            encoding="utf-8"
        )

        assert "references={issue.references}" in source

    def test_the_control_does_not_redraft_on_every_render(self):
        """`references = []` in the parameter list is a new array identity each
        render, and the draft effect depends on it - so every keystroke on the
        page would re-fire a model call and overwrite what was being typed."""
        import pathlib

        source = pathlib.Path("../frontend/src/components/investigation/AskTaxpayer.tsx").read_text(
            encoding="utf-8"
        )

        assert "references = NONE," in source
        assert "const NONE: string[] = []" in source


class TestAReadingGroupNamesItsRows:
    """The sixth surface, and the one with a trap in it.

    A reading group holds its members, so the rows were always there to name.
    What makes it different from the other two is that an auditor can take a row
    *out* of the group: excluded rows leave the decision and leave the figures,
    and the count beside the request is already the selected count. Naming the
    whole population would put a transaction the auditor deliberately removed in
    front of the taxpayer, under a sentence saying how many there are that
    contradicts the list beneath it.
    """

    def _source(self) -> str:
        import pathlib

        return pathlib.Path("../frontend/src/components/investigation/ReadingGroups.tsx").read_text(
            encoding="utf-8"
        )

    def test_the_request_names_the_rows(self):
        assert "references={references}" in self._source()

    def test_it_names_the_selected_rows_and_not_the_population(self):
        source = self._source()

        assert "group.members.filter((row) => !row.excludedByAuditor)" in source

    def test_the_rows_named_are_the_rows_counted(self):
        """`count` is `group.selected`, which is the members an auditor has not
        excluded. A request whose list and whose count disagree is one the
        recipient cannot reconcile, and it is the auditor who looks wrong."""
        source = self._source()
        bar = source[source.index("function AskBar(") :]
        bar = bar[: bar.index("\n/**", 1)]

        assert "count={group.selected}" in bar
        assert "excludedByAuditor" in bar

    def test_the_derivation_is_memoised(self):
        """The draft effect depends on this array. A fresh one per render is a
        model call per keystroke, over whatever was being typed."""
        source = self._source()

        assert "const references = useMemo(" in source
        assert "[group.members]," in source

    def test_an_unsettled_group_names_them_and_still_asks_what_they_were_for(self):
        """The two halves compose. What is unestablished is the nature of the
        transactions, and which transactions is the part the recipient needs in
        order to go and establish it."""
        drafted = compose(
            Material(
                subject="Article 50 - gifts and hospitality",
                count=3,
                unsettled=True,
                references=("PI-2001", "PI-2002", "PI-2003"),
            )
        )

        assert "The records concerned are PI-2001, PI-2002 and PI-2003." in drafted.question
        assert "do not establish what they were for" in drafted.question
        assert drafted.question.index("PI-2001") < drafted.question.index("do not establish")

    def test_a_row_the_file_gave_no_reference_is_not_named_as_a_blank(self):
        """A bank line can arrive with nothing in its reference column.

        The blank is dropped from the list and *not* from the population: three
        rows were found, one can be named, and the sentence says so. Dropping it
        from the count instead would understate what the auditor is asking
        about; printing it as an empty entry would read as a record whose
        identifier went missing rather than one the file never gave.
        """
        drafted = compose(Material(subject="Deposits", count=3, references=("BS-14", "", "  ")))

        assert "The records concerned include BS-14, and 2 others." in drafted.question
        assert ", ," not in drafted.question
        assert "and  and" not in drafted.question


class TestTheCheckNamesTheDocument:
    """Which document to ask for was the auditor's to supply, and never was.

    The picker opened on "Choose a document…" over a list of twenty-two kinds,
    on a request where the check behind it had already written down which
    document settles it. 92 of the 109 rules declare one; so does every reading
    question; the Rules page has printed them as "settled by" since it was
    written. Nothing read it on the way to a letter, so a request went out
    saying "provide any supporting documentation" while the rule that raised it
    said "the general ledger".

    It was never a question for a model either, and must not become one. Which
    document answers a question is a property of the question - the same for
    every taxpayer it is ever put to - so it is declared beside the check and
    carried, and a surface that declares nothing claims nothing.
    """

    def test_the_question_asks_for_the_document_the_check_named(self):
        drafted = compose(
            Material(
                subject="Classified, and no comparison against the books reads it",
                count=3,
                references=("111001", "211101", "311101"),
                settled_by=(DocumentKind.GENERAL_LEDGER,),
            )
        )

        assert "General ledger" in drafted.question
        assert "any supporting documentation" not in drafted.question

    def test_a_check_naming_several_lists_them_all(self):
        drafted = compose(
            Material(
                subject="Purchases against what the taxpayer actually sells",
                count=12,
                settled_by=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CONTRACT),
            )
        )

        assert "Purchase invoices and Contracts" in drafted.question

    def test_a_check_naming_nothing_claims_nothing(self):
        """The half that keeps this honest.

        A document inferred here from the subject's words would be a fabricated
        basis in a letter sent under a statutory process - and it would be
        indistinguishable, on the screen, from one the rule actually declared.
        """
        drafted = compose(Material(subject="Sales reconciliation"))

        assert "any supporting documentation" in drafted.question
        assert "the following:" not in drafted.question

    def test_the_rule_s_own_words_still_lead(self):
        """Rule 5: the rulebook says what is wanted, the declaration says from what."""
        drafted = compose(
            Material(
                subject=HEADLINE,
                remediation=REMEDIATION,
                settled_by=(DocumentKind.PURCHASE_INVOICE,),
            )
        )

        assert "the supplier's tax invoice showing a valid VAT registration number" in drafted.question
        assert "Purchase invoices" in drafted.question
        assert drafted.basis == RULE_TEXT

    def test_a_document_ask_leaves_one_named_to_the_heading(self):
        """The letter prints the document as its own heading. Twice is noise."""
        drafted = compose(
            Material(
                subject="Expenditure whose input tax may be restricted",
                ask_kind=AskKind.DOCUMENT,
                count=4,
                settled_by=(DocumentKind.PURCHASE_INVOICE,),
            )
        )

        assert "Purchase invoices" not in drafted.question

    def test_a_document_ask_naming_several_states_them(self):
        """No single heading covers two, and the dialog has no picker to show them."""
        drafted = compose(
            Material(
                subject="Purchases against what the taxpayer actually sells",
                ask_kind=AskKind.DOCUMENT,
                count=12,
                settled_by=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CONTRACT),
            )
        )

        assert "The documents needed are Purchase invoices and Contracts" in drafted.question

    def test_naming_the_documents_is_not_an_opener(self):
        """An opener warns that the platform had nothing but a title. This is not that."""
        drafted = compose(
            Material(
                subject="Trial balance readings and classification",
                settled_by=(DocumentKind.GENERAL_LEDGER,),
            )
        )

        assert drafted.opener_only is False

    async def test_the_endpoint_carries_the_declaration(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={
                "ask_kind": "INFORMATION",
                "subject": "Classified, and no comparison against the books reads it",
                "references": ["111001", "211101", "311101"],
                "settled_by": ["GENERAL_LEDGER"],
            },
        )

        assert response.status_code == 200, response.text
        assert "General ledger" in response.json()["question"]


class TestEveryReadingQuestionSaysWhatWouldAnswerIt:
    """The surface the complaint came from, and the one with no rule behind it.

    A reading question has no `RuleSpec`, so it had nowhere to declare this and
    the ask control it carries had nothing to offer. The declaration now sits on
    the question, written by whoever wrote the question, which is the same hand
    and the same register as `evidence_hints` on the rules.
    """

    def test_each_one_declares_something(self):
        from app.investigation.readings import classification, rules

        for card in (classification(), *rules()):
            for question in card.questions:
                assert question.settled_by, f"{card.number}/{question.key} names no document"

    def test_none_of_them_asks_for_what_it_is_already_reading(self):
        """A request for the trial balance in order to read the trial balance.

        It is the failure mode a declaration invites: the document in front of
        you is the obvious thing to name, and it is the one thing the taxpayer
        has already sent.
        """
        from app.domain.documents import DocumentKind as Kind
        from app.investigation.readings import classification, rules

        reads = {
            "LEDGER_ACCOUNTS": Kind.TRIAL_BALANCE,
            "PURCHASES": Kind.PURCHASE_REGISTER,
            "IMPORTS_VAT_PAID": Kind.CUSTOMS_IMPORT,
            "IMPORTS_VAT_DEFERRED": Kind.CUSTOMS_IMPORT,
        }
        for card in (classification(), *rules()):
            for question in card.questions:
                if question.population is None:
                    continue
                already = reads.get(question.population.key)
                assert already not in question.settled_by, (
                    f"{card.number}/{question.key} asks for the document it is reading"
                )

    async def test_the_view_hands_them_to_the_screen(self, client, case_id):
        response = await client.get(f"/api/cases/{case_id}/investigation/readings")

        assert response.status_code == 200, response.text
        body = response.json()
        card = body["classification"]
        assert [option["value"] for option in card["settled_by"]] == ["GENERAL_LEDGER"]
        assert card["questions"][0]["settled_by"][0]["label"] == "General ledger"


class TestARuleHandsOverItsEvidenceHints:
    """92 of 109 rules already declared it, and only the Rules page ever read it."""

    @staticmethod
    def _row(code):
        """A stored result for one rule, with that rule's own category.

        Built from the registry rather than written out, so the fixture cannot
        claim a category the rule does not have - which is the shape of mistake
        that makes a test pass against a rule nobody runs.
        """
        from app.rules.registry import get_rule

        spec = get_rule(code).spec

        class Row:
            rule_code = code
            rule_name = spec.name
            category = spec.category
            status = "EXCEPTION"
            severity = spec.severity
            records_evaluated = 10
            records_affected = 2
            amount_affected = None
            vat_impact = None
            metrics: dict = {}
            skipped_reason = None
            summary = ""
            qualified_by: list = []
            rested_on: list = []

        return Row()

    def test_the_result_carries_what_the_rule_declared(self):
        from app.investigation.service import _result_out
        from app.rules.catalogue import catalogue  # noqa: F401  - loads every rule module

        out = _result_out(self._row("BNK-BAL-001"))

        assert [option.value for option in out.settled_by] == [DocumentKind.BANK_STATEMENT]
        assert out.settled_by[0].label == "Bank statement"

    def test_a_rule_that_declares_nothing_hands_over_nothing(self):
        """`descriptions.py` says in as many words that no document would settle
        its rules - a line describing nothing is not a thing a taxpayer can
        send. An empty declaration has to stay empty rather than fall back to
        something plausible."""
        from app.investigation.service import _result_out
        from app.rules.catalogue import catalogue  # noqa: F401
        from app.rules.registry import all_rules

        bare = next(rule.spec.code for rule in all_rules() if not rule.spec.evidence_hints)

        assert _result_out(self._row(bare)).settled_by == []


class TestThePickerStopsAskingForWhatTheCheckAlreadySaid:
    """What the auditor saw: "Choose a document…" over twenty-two kinds.

    Every one of them wrong except the one the rule had written down, and the
    rule's answer nowhere on the screen. These read the source because there is
    no frontend test runner here; a rendering test would be better and a rule
    nothing enforces is one that comes back.
    """

    @staticmethod
    def _read(name):
        import pathlib

        return pathlib.Path(f"../frontend/src/components/investigation/{name}").read_text(encoding="utf-8")

    def test_one_named_document_opens_already_chosen(self):
        source = self._read("AskTaxpayer.tsx")

        assert "settledBy.length === 1 ? settledBy[0].value : ''" in source

    def test_several_named_documents_replace_the_picker(self):
        """An auditor cannot pick one when the answer is two, and a list that
        makes them is a list that makes them pick the wrong one."""
        source = self._read("AskTaxpayer.tsx")

        assert "asking === 'DOCUMENT' && several ?" in source
        assert "Named by the check that raised this." in source

    def test_several_named_documents_are_requested_as_their_own_items(self):
        """One kind per ask, because that is what an arriving file is matched
        against. Both under one kind reads as answered when half turns up."""
        source = self._read("AskTaxpayer.tsx")

        assert "? settledBy.map((option) => option.value)" in source

    def test_the_declaration_reaches_the_draft(self):
        source = self._read("AskTaxpayer.tsx")

        assert "settledBy: settledBy.map((option) => option.value)," in source

    def test_the_default_is_a_stable_identity(self):
        """Same reason as `NONE`: the draft effect depends on it, and a fresh
        array per render is a model call per keystroke over what was typed."""
        source = self._read("AskTaxpayer.tsx")

        assert "const NOTHING_DECLARED: DocumentKindOption[] = []" in source
        assert "settledBy = NOTHING_DECLARED," in source

    def test_the_surfaces_hand_over_what_their_check_declared(self):
        assert "settledBy={result.settledBy}" in self._read("ValidationFindings.tsx")
        readings = self._read("ReadingsTab.tsx")
        assert "settledBy={rule.settledBy}" in readings
        assert "settledBy={question.settledBy}" in readings

    def test_every_population_has_an_ask_of_its_own(self):
        """The guard that caused the complaint.

        `ORDINARY` groups were given no ask bar, on the reasoning that nothing
        is in question about rows no provision reaches. On the classification
        card every group is ORDINARY, so no group on it had an ask control that
        knew which accounts it was about - and the one left, at the foot of the
        card, knew the rule's name and nothing else. An auditor looking at
        111001, 211101 and 311101 got "Trial balance readings and
        classification. Please explain the position."
        """
        source = self._read("ReadingGroups.tsx")

        assert "group.kind === 'ORDINARY' ? null : (" not in source
        assert "settledBy={settledBy}" in source

    def test_the_preselection_survives_a_card_that_loaded_late(self):
        """`useState` reads its argument once. A card mounted before its view
        resolved would keep the empty picker it was born with."""
        source = self._read("AskTaxpayer.tsx")

        assert "setDocumentKind((current) => current || settledBy[0].value)" in source

    def test_a_half_landed_request_says_so(self):
        """Two asks, one create each. "The ask was not recorded" over a case now
        holding the first of them is the auditor pressing again, and the
        taxpayer being asked for the ledger twice."""
        source = self._read("AskTaxpayer.tsx")

        assert "${landed} of ${wanted.length} were added" in source
