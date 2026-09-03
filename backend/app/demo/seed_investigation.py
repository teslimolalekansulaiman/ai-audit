"""Loads a full investigation into one case, so the workspace has a story to show.

Runs against the API rather than the service layer, so what the demo produces is
exactly what the UI produces. Idempotent in the sense that re-running it adds
rounds to the same case; drop and re-migrate for a clean slate.

    python -m app.demo.seed_investigation [--api http://127.0.0.1:8000/api] [--case VAT-2026-00001]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.error
import urllib.request
import uuid
from datetime import date, timedelta

from .pack import SEED, PackSpec, _build_sales, generate_evidence, generate_pack

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: The evidence the demo taxpayer supplies, matched to what generate_evidence builds.
ANSWERED_KINDS = ("TRIAL_BALANCE", "SALES_INVOICE")

#: The pack's registers name this taxpayer and cover its case period, so the
#: demo lands on the case the data actually belongs to.
PACK_TAXPAYER = "Al Faisaliah Retail Group"


def _call(method: str, url: str, payload: object | None = None) -> object:
    body = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(url, data=body, method=method)
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:  # surface the API's own message
        raise SystemExit(f"{method} {url} -> {error.code}: {error.read().decode()[:400]}") from error


def _upload(
    url: str, kind: str, files: list[tuple[str, bytes]], request_item_id: str | None = None
) -> object:
    """Multipart by hand: the pack is generated in memory, so there is no file to post."""
    boundary = f"----seed{uuid.uuid4().hex}"
    parts: list[bytes] = []

    def field(name: str, value: str) -> None:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )

    field("document_kind", kind)
    if request_item_id:
        field("request_item_id", request_item_id)
    for filename, data in files:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{filename}"\r\n'
            f"Content-Type: {XLSX}\r\n\r\n".encode()
        )
        parts.append(data)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())

    request = urllib.request.Request(url, data=b"".join(parts), method="POST")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    try:
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"POST {url} -> {error.code}: {error.read().decode()[:400]}") from error


def _settle_blocking_exceptions(base: str, officer: str) -> None:
    """Accepts each open Critical with a reason, as an auditor would have to.

    The gate refuses a sign-off while one stands, and accepting one is a real
    decision: it says the auditor read the exception and chose to conclude
    anyway. The note is required by the API for exactly that reason, so the demo
    records a specific one rather than a blank.
    """
    settled = 0
    for phase in (1, 2):
        log = _call("GET", f"{base}/exceptions?phase={phase}")
        assert isinstance(log, dict)
        for row in log.get("exceptions", []):
            if row["severity"] != "CRITICAL" or row["status"] not in {"OPEN", "IN_REVIEW"}:
                continue
            _call(
                "PATCH",
                f"{base}/exceptions/{row['id']}",
                {
                    "status": "ACCEPTED",
                    "owner": officer,
                    "note": (
                        f"Accepted on the evidence held: {row['rule_id']} remains unexplained "
                        f"after the taxpayer's response, and is carried into the findings rather "
                        f"than holding up the conclusion."
                    ),
                },
            )
            settled += 1
    if settled:
        print(f"  accepted {settled} Critical exception(s) with a reason recorded")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000/api")
    parser.add_argument("--case", default=None, help=f"Case number; defaults to the {PACK_TAXPAYER} case.")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Carry on past the investigation: letters, decisions, finalization and the report.",
    )
    args = parser.parse_args()

    cases = _call("GET", f"{args.api}/cases")
    assert isinstance(cases, list) and cases, "No cases; run the case seed first."
    if args.case:
        matches = [c for c in cases if c["case_number"] == args.case]
        if not matches:
            return _fail(f"No case numbered {args.case}.")
        case = matches[0]
    else:
        owned = [c for c in cases if c["taxpayer"]["name"] == PACK_TAXPAYER]
        if not owned:
            return _fail(f"No case for {PACK_TAXPAYER}; run the case seed first.")
        case = min(owned, key=lambda c: c["case_number"])

    base = f"{args.api}/cases/{case['id']}/investigation"
    print(f"Seeding {case['case_number']} - {case['taxpayer']['name']}")

    # The data belongs to the case it is attached to: the taxpayer named in the
    # registers, the period under audit, and figures seeded from the case
    # number, so two cases never carry identical books.
    spec = PackSpec(
        taxpayer=case["taxpayer"]["name"],
        period_from=date.fromisoformat(case["tax_period_from"]),
        period_to=date.fromisoformat(case["tax_period_to"]),
        seed=SEED + int("".join(c for c in case["case_number"] if c.isdigit()) or 0),
    )
    # A quarter reads as its quarter; anything longer reads as its years.
    if (spec.period_to - spec.period_from).days <= 100:
        period = f"{spec.period_from.year}-Q{(spec.period_from.month - 1) // 3 + 1}"
    elif spec.period_from.year == spec.period_to.year:
        period = str(spec.period_from.year)
    else:
        period = f"{spec.period_from.year}-{spec.period_to.year}"

    # --- the initial pack -------------------------------------------------
    pack = generate_pack(spec)
    for kind, filename, data in (
        ("VAT_RETURN", f"vat-return-{period}.xlsx", pack.vat_return),
        ("SALES_REGISTER", f"sales-register-{period}.xlsx", pack.sales_register),
        ("PURCHASE_REGISTER", f"purchase-register-{period}.xlsx", pack.purchase_register),
    ):
        result = _upload(f"{base}/documents", kind, [(filename, data)])
        assert isinstance(result, dict)
        if result["rejected"]:
            return _fail(f"{kind} rejected: {result['rejected']}")
        print(f"  uploaded {filename}")

    # --- round 1 ----------------------------------------------------------
    round1 = _call("POST", f"{base}/rounds", {"trigger": "INITIAL"})
    assert isinstance(round1, dict)
    print(f"  round 1: {_describe(round1)}")

    # --- approve the recommendations the taxpayer will actually answer ----
    # Deliberately a subset: the demo is about a partial response, not a tidy one.
    evidence = _call("GET", f"{base}/evidence")
    assert isinstance(evidence, dict)
    recommendations = evidence["recommendations"]
    approved = [
        next(r["id"] for r in recommendations if r["document_kind"] == kind)
        for kind in ANSWERED_KINDS
        if any(r["document_kind"] == kind for r in recommendations)
    ]
    if len(approved) != len(ANSWERED_KINDS):
        return _fail(f"Expected recommendations for {ANSWERED_KINDS}; got {len(approved)}.")
    for recommendation_id in approved:
        _call("PATCH", f"{base}/recommendations/{recommendation_id}", {"status": "APPROVED"})
    print(f"  approved {len(approved)} of {len(recommendations)} recommendations")

    request = _call(
        "POST",
        f"{base}/requests",
        {
            "recommendation_ids": approved,
            "notes": "Please provide the supporting documents listed below for the Q1 2025 desk audit.",
        },
    )
    assert isinstance(request, dict)

    # The letter that carries the request. Left undrafted without --full, so a
    # partly-worked case still has that step to show.
    if args.full:
        letter = _call(
            "POST",
            f"{base}/correspondence/request",
            {
                "request_id": request["id"],
                "due_at": (spec.period_to + timedelta(days=180)).isoformat(),
                "auditor_note": "Please direct any queries to the audit officer named below.",
            },
        )
        assert isinstance(letter, dict)
        _call(
            "PATCH",
            f"{base}/correspondence/{letter['id']}",
            {"status": "APPROVED", "approved_by": case["team"]["officer"]},
        )
        print(f"  drafted and approved: {letter['subject'][:60]}")

    _call("PATCH", f"{base}/requests/{request['id']}", {"status": "SENT"})
    print(f"  sent {request['request_number']}")

    # --- the taxpayer answers, partially ---------------------------------
    # Same seed, so the evidence references invoices that are really in the register.
    _, sales_rows, _ = _build_sales(random.Random(spec.seed), spec)
    documents = generate_evidence(sales_rows)
    items = {item["document_kind"]: item["id"] for item in request["items"]}
    for kind, filename, data in (
        ("SALES_INVOICE", "sales-invoices-sample.xlsx", documents["sales_invoices"]),
        ("TRIAL_BALANCE", f"trial-balance-{period}.xlsx", documents["trial_balance"]),
    ):
        result = _upload(f"{base}/documents", kind, [(filename, data)], items.get(kind))
        assert isinstance(result, dict)
        if result["rejected"]:
            return _fail(f"{kind} rejected: {result['rejected']}")
        print(f"  received {filename}")
    _call("PATCH", f"{base}/requests/{request['id']}", {"status": "RECEIVED"})

    # --- round 2, over the enlarged evidence base -------------------------
    round2 = _call("POST", f"{base}/rounds", {"trigger": "ENHANCED"})
    assert isinstance(round2, dict)
    print(f"  round 2: {_describe(round2)}")

    # --- the auditor works through the material issues --------------------
    officer = case["team"]["officer"]
    flags = _call("GET", f"{base}/flags")
    assert isinstance(flags, dict)
    confirmable = [
        f
        for f in flags["flags"]
        if f["severity"] in {"HIGH", "CRITICAL"} and f["vat_impact"] not in (None, "0.00")
    ]
    if confirmable:
        target = max(confirmable, key=lambda f: abs(float(f["vat_impact"])))
        _call(
            "POST",
            f"{base}/flags/{target['flag_id']}/decision",
            {
                "decision": "CONFIRM_FINDING",
                "rationale": (
                    "The reconciling difference is unexplained after the taxpayer's response. "
                    "Assessed on the reconciliation evidence on file."
                ),
                "decided_by": officer,
            },
        )
        print(f"  confirmed finding on {target['flag_code']}")

    if not args.full:
        return _report_summary(base, case)

    # A real audit does not leave every issue open. The rest are decided so the
    # outcome reads as one an auditor actually worked through - some resolved
    # by the investigation itself, some accepted, some still under review.
    _decide_remaining(base, confirmable, officer)

    # --- the Critical exceptions standing between this and sign-off -------
    # A Critical refuses sign-off while nothing has been concluded, and one
    # left standing past that is recorded as carried open. An auditor working
    # a case properly deals with them before finalizing: each is resolved, or
    # accepted with a reason recorded against them. Doing that here is what
    # makes --full reach the report it promises with nothing carried open.
    _settle_blocking_exceptions(base, officer)

    # --- finalize: the warnings, then the auditor's confirmation ----------
    warned = _call("POST", f"{base}/outcome/finalize", {"finalized_by": officer})
    assert isinstance(warned, dict)
    if warned.get("requires_confirmation"):
        for warning in warned.get("warnings", []):
            print(f"  warning: {warning['message']}")
    finalized = _call(
        "POST",
        f"{base}/outcome/finalize",
        {
            "finalized_by": officer,
            "acknowledge_warnings": True,
            "note": "Concluded on the evidence held; remaining items noted for future audits.",
        },
    )
    assert isinstance(finalized, dict)
    print(f"  finalized as version {finalized['version']} by {finalized['finalized_by']}")

    # --- the audit report, populated into the supplied template -----------
    report = _call("POST", f"{base}/report", {})
    assert isinstance(report, dict)
    populated = sum(
        1 for section in report["sections"] for block in section["blocks"] if block["source"] == "POPULATED"
    )
    total_fields = sum(len(section["blocks"]) for section in report["sections"])
    print(
        f"  report: {report['template_name']} - {populated}/{total_fields} fields populated, "
        f"{report['fields_needing_input']} awaiting the auditor"
    )

    # The auditor fills two of the rows the case cannot supply.
    for section_key, block_key, value in (
        ("audit_case_information", "audit_case_type", "Limited Scope Audit"),
        (
            "audit_outcome",
            "audit_objectives",
            "Verify that output VAT declared for the period follows from the sales records, "
            "and that input VAT claimed is supported and deductible.",
        ),
    ):
        _call(
            "PATCH",
            f"{base}/report",
            {"section_key": section_key, "block_key": block_key, "value": value},
        )
    print("  auditor completed 2 fields the case does not hold")

    # --- the taxpayer findings communication ------------------------------
    findings_letter = _call(
        "POST",
        f"{base}/correspondence/findings",
        {
            "due_at": (spec.period_to + timedelta(days=240)).isoformat(),
            "auditor_note": "Please contact the audit officer named below to discuss the above.",
        },
    )
    assert isinstance(findings_letter, dict)
    print(f"  drafted: {findings_letter['subject']}")

    return _report_summary(base, case)


def _decide_remaining(base: str, confirmed: list, officer: str) -> None:
    """Records a decision on the material issues left open.

    Spread across outcomes on purpose: an audit where every flag becomes a
    finding is not one an auditor would recognise.
    """
    settled = {f["flag_id"] for f in confirmed[:1]}
    outcome = _call("GET", f"{base}/outcome")
    assert isinstance(outcome, dict)

    choices = [
        ("RESOLVE", "Answered by the register itself once the full population was reviewed."),
        ("ACCEPT_EXPLANATION", "The taxpayer's explanation is supported by the evidence supplied."),
        ("KEEP_UNDER_REVIEW", "Held open pending the further documentation requested."),
    ]
    decided = 0
    for index, issue in enumerate(outcome["issues"]):
        if issue["flag_id"] in settled or issue.get("decision"):
            continue
        decision, rationale = choices[index % len(choices)]
        _call(
            "POST",
            f"{base}/flags/{issue['flag_id']}/decision",
            {"decision": decision, "rationale": rationale, "decided_by": officer},
        )
        decided += 1
    print(f"  recorded {decided} further auditor decision(s)")


def _report_summary(base: str, case: dict) -> int:
    outcome = _call("GET", f"{base}/outcome")
    assert isinstance(outcome, dict)
    counters = outcome["counters"]
    print(
        f"Done. Open {case['case_number']} in the UI. "
        f"{outcome['status_label']}: {counters['findings']} finding(s), "
        f"{counters['open_flags']} open flag(s), "
        f"confirmed VAT impact SAR {counters['confirmed_vat_impact'] or '0.00'}."
    )
    return 0


def _describe(round_: dict) -> str:
    """One line from whatever the round's summary block happens to carry."""
    summary = round_.get("summary") or {}
    parts = [f"{key.replace('_', ' ')} {value}" for key, value in sorted(summary.items())]
    return ", ".join(parts) or f"round {round_['round_number']} {round_['status']}"


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
