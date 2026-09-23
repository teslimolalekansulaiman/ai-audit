"""Loads the demo dataset.

    python -m app.seed                      # add whichever demo cases are not there yet
    python -m app.seed --only "test case"   # add only the ones whose name matches
    python -m app.seed --reset              # wipe audit data first, then seed

Runs synchronously against the same database as the API.

Without ``--reset`` this adds the demo cases the database does not already
hold and leaves everything else alone, so a new one can reach a database
somebody is already working in. It used to stop at the first existing case,
which meant a newly added demo case could only be seen by wiping the uploads,
investigations and letters that were there - a price nobody would pay to look
at a caseload row, so in practice the new case was never seen at all.

Presence is decided on the taxpayer's name, which is what the demo specs are
identified by. A case somebody renamed is seeded again under its original name
rather than silently skipped: seeding a duplicate is visible and deletable, and
skipping it leaves the operator staring at a caseload missing the one row they
ran this for.
"""

import argparse
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from .config import get_settings
from .domain.documents import DocumentKind
from .domain.status import STATUS_ORDER, CaseStatus, TaxpayerSize
from .investigation.enums import (
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    RequestItemStatus,
    RequestStatus,
)
from .investigation.models import Correspondence, RequestItem, TaxpayerRequest
from .models import AuditCase, CaseStatusEvent, Taxpayer, TaxpayerActivity
from .seed_data import SEED_CASES


def _status_history(
    target: CaseStatus, created_at: datetime, last_update_at: datetime
) -> list[tuple[CaseStatus | None, CaseStatus, datetime]]:
    """Reconstructs a plausible transition trail ending at ``target``.

    The opening event sits at ``created_at``, the final transition at
    ``last_update_at``, and any intermediate steps are spread evenly between.
    """
    target_index = STATUS_ORDER.index(target)
    history: list[tuple[CaseStatus | None, CaseStatus, datetime]] = [(None, STATUS_ORDER[0], created_at)]
    if target_index == 0:
        return history

    span = (last_update_at - created_at) / target_index
    for step in range(1, target_index + 1):
        moment = last_update_at if step == target_index else created_at + span * step
        history.append((STATUS_ORDER[step - 1], STATUS_ORDER[step], moment))
    return history


def _case_number(year: int, index: int, taken: set[str]) -> str:
    """``VAT-<year>-<index>``, advanced past anything already in the database.

    The index is the spec's position, so a given demo case keeps its number
    across runs. It is only advanced where that number belongs to something
    else - a case created by hand, or a demo case seeded in a year the clock
    has since left - because the alternative is an insert that fails on the
    unique constraint and takes the whole seed down with it.
    """
    while (number := f"VAT-{year}-{index:05d}") in taken:
        index += 1
    taken.add(number)
    return number


def _seed_response(session: Session, case: AuditCase, spec: dict, now: datetime) -> None:
    """The request the taxpayer was sent, its items, and the reminders that chased it.

    Everything here is a date. The response state is derived on every read from
    how long ago the request went out and which numbered reminders have been
    sent, so a case seeded at day 63 with two reminders behind it is at the
    decision rung because that is what those facts mean - and it is still there
    next week, because the offsets move with the day the seed runs.
    """
    sent_at = now - timedelta(days=spec["sent_days_ago"])
    request = TaxpayerRequest(
        case_id=case.id,
        request_number=spec["request_number"],
        status=RequestStatus.SENT,
        created_at=sent_at,
        sent_at=sent_at,
        due_at=(sent_at + timedelta(days=spec["due_days_after_sending"])).date(),
        notes="",
    )
    session.add(request)
    session.flush()

    for kind, description, status in spec["items"]:
        session.add(
            RequestItem(
                request_id=request.id,
                document_kind=DocumentKind(kind),
                description=description,
                status=RequestItemStatus(status),
            )
        )

    listing = "\n".join(f"  - {description}" for _, description, _ in spec["items"])
    for number, days_ago in enumerate(spec["reminders_sent_days_ago"], start=1):
        reminder_sent_at = now - timedelta(days=days_ago)
        # Fixed text, not the composer's output. The composer retrieves the
        # provisions it quotes from the regulatory corpus at the moment it
        # drafts, and a seeded letter cannot do that - so this one states the
        # position and cites nothing, rather than carrying an article number
        # that no retrieval stands behind.
        body = (
            f"Further to our request {request.request_number} of "
            f"{sent_at.date().isoformat()}, the following has not been received:\n\n"
            f"{listing}\n\n"
            f"Please provide it by {(reminder_sent_at + timedelta(days=14)).date().isoformat()}."
        )
        if number >= 2:
            body += (
                "\n\nWhere the information requested is not provided, the audit may be "
                "concluded on the basis of the information available. The treatment of "
                "this case, and any consequence of the information not being provided, "
                "remains a matter for the auditor to decide."
            )
        session.add(
            Correspondence(
                case_id=case.id,
                request_id=request.id,
                kind=CorrespondenceType.FOLLOW_UP_REQUEST,
                status=CorrespondenceStatus.SENT,
                origin=CorrespondenceOrigin.COMPOSED,
                reminder_number=number,
                sent_at=reminder_sent_at,
                due_at=(reminder_sent_at + timedelta(days=14)).date(),
                recipient=spec.get("recipient", ""),
                subject=f"{'Second reminder' if number >= 2 else 'Reminder'}: request "
                f"{request.request_number}",
                body=body,
                generated_body=body,
                created_at=reminder_sent_at,
                updated_at=reminder_sent_at,
            )
        )


def seed(session: Session, *, reset: bool = False, only: Sequence[str] = ()) -> list[str]:
    """Inserts the demo cases that are not there yet. Returns the names created.

    ``only`` narrows the dataset to the specs whose name contains one of the
    strings given, matched without regard to case. It exists because the demo
    dataset and a working database are not the same thing: somebody who wants
    the three response-standard cases on a caseload they have been building for
    a week does not also want ten unrelated companies on it, and without a
    filter their only options are all of them or none.
    """
    if reset:
        session.execute(delete(CaseStatusEvent))
        session.execute(delete(AuditCase))
        session.execute(delete(TaxpayerActivity))
        session.execute(delete(Taxpayer))
        session.flush()

    present = set(session.scalars(select(Taxpayer.name)).all())
    taken = set(session.scalars(select(AuditCase.case_number)).all())

    wanted = tuple(term.casefold() for term in only)
    now = datetime.now(UTC)
    created: list[str] = []

    for index, spec in enumerate(SEED_CASES, start=1):
        if spec["name"] in present:
            continue
        if wanted and not any(term in spec["name"].casefold() for term in wanted):
            continue
        created_at = now - timedelta(days=spec["created_days_ago"])
        last_update_at = now - timedelta(days=spec["updated_days_ago"])

        taxpayer = Taxpayer(
            name=spec["name"],
            tin=spec["tin"],
            vat_number=f"{spec['tin']}{spec['branch']}03",
            contact_phone=spec["phone"],
            contact_address=spec["address"],
            email=spec["email"],
            size=TaxpayerSize(spec["size"]),
            created_at=created_at,
        )
        for position, code in enumerate(spec["activity_codes"]):
            taxpayer.activities.append(TaxpayerActivity(activity_code=code, position=position))
        session.add(taxpayer)
        session.flush()

        status = CaseStatus(spec["status"])
        # The case number carries the year the case was opened.
        case = AuditCase(
            case_number=_case_number(created_at.year, index, taken),
            taxpayer_id=taxpayer.id,
            status=status,
            created_at=created_at,
            last_status_update_at=last_update_at,
            audited_before=spec["audited_before"],
            previous_findings=spec["previous_findings"],
            creation_reason=spec["creation_reason"],
            tax_period_from=datetime.strptime(spec["tax_period_from"], "%Y-%m-%d").date(),
            tax_period_to=datetime.strptime(spec["tax_period_to"], "%Y-%m-%d").date(),
            audit_manager=spec["manager"],
            audit_supervisor=spec["supervisor"],
            audit_officer=spec["officer"],
        )
        session.add(case)
        session.flush()

        for from_status, to_status, moment in _status_history(status, created_at, last_update_at):
            session.add(
                CaseStatusEvent(
                    case_id=case.id,
                    from_status=from_status,
                    to_status=to_status,
                    changed_at=moment,
                    note="Case opened." if from_status is None else "",
                )
            )

        if response := spec.get("response"):
            _seed_response(session, case, {**response, "recipient": spec["email"]}, now)

        created.append(spec["name"])

    session.commit()
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the AI E-Audit database.")
    parser.add_argument("--reset", action="store_true", help="Delete existing audit data first.")
    parser.add_argument(
        "--only",
        nargs="+",
        default=(),
        metavar="TEXT",
        help="Seed only the demo cases whose name contains one of these, ignoring case.",
    )
    args = parser.parse_args()

    engine = create_engine(get_settings().sync_database_url)
    with Session(engine) as session:
        created = seed(session, reset=args.reset, only=args.only)

    # The names, not a count: somebody who passed --only needs to know which
    # specs it matched, and "Seeded 0" with no explanation reads as a failure
    # when it usually means the filter matched nothing.
    if created:
        print(f"Seeded {len(created)} audit case(s):")
        for name in created:
            print(f"  - {name}")
    elif args.only:
        print("Nothing matched, or every matching case is already there.")
    else:
        print("Every demo case is already there; nothing to do.")


if __name__ == "__main__":
    main()
