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

from .pack import SEED, _build_sales, generate_evidence, generate_pack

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000/api")
    parser.add_argument("--case", default=None, help=f"Case number; defaults to the {PACK_TAXPAYER} case.")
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

    # --- the initial pack -------------------------------------------------
    pack = generate_pack()
    for kind, filename, data in (
        ("VAT_RETURN", "vat-return-2025-Q1.xlsx", pack.vat_return),
        ("SALES_REGISTER", "sales-register-2025-Q1.xlsx", pack.sales_register),
        ("PURCHASE_REGISTER", "purchase-register-2025-Q1.xlsx", pack.purchase_register),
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
    _call("PATCH", f"{base}/requests/{request['id']}", {"status": "SENT"})
    print(f"  sent {request['request_number']}")

    # --- the taxpayer answers, partially ---------------------------------
    # Same seed, so the evidence references invoices that are really in the register.
    _, sales_rows, _ = _build_sales(random.Random(SEED))
    documents = generate_evidence(sales_rows)
    items = {item["document_kind"]: item["id"] for item in request["items"]}
    for kind, filename, data in (
        ("SALES_INVOICE", "sales-invoices-sample.xlsx", documents["sales_invoices"]),
        ("TRIAL_BALANCE", "trial-balance-2025-Q1.xlsx", documents["trial_balance"]),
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

    # --- the auditor confirms the clearest finding ------------------------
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
                "decided_by": "Audit Officer",
            },
        )
        print(f"  confirmed finding on {target['flag_code']}")

    assessment = _call("GET", f"{base}/assessment")
    assert isinstance(assessment, dict)
    print(
        f"Done. Open {case['case_number']} in the UI. "
        f"Assessment: {len(assessment['issues'])} material issue(s), "
        f"{len(assessment['findings'])} finding(s), "
        f"confirmed VAT impact SAR {assessment['confirmed_vat_impact']}."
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
