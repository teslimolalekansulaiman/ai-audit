"""Loads the demo dataset.

    python -m app.seed            # seed only when the database is empty
    python -m app.seed --reset    # wipe audit data first, then seed

Runs synchronously against the same database as the API.
"""

import argparse
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .domain.status import STATUS_ORDER, CaseStatus, TaxpayerSize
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


def seed(session: Session, *, reset: bool = False) -> int:
    """Inserts the demo cases. Returns the number created."""
    if reset:
        session.execute(delete(CaseStatusEvent))
        session.execute(delete(AuditCase))
        session.execute(delete(TaxpayerActivity))
        session.execute(delete(Taxpayer))
        session.flush()
    elif session.scalar(select(func.count(AuditCase.id))):
        return 0

    now = datetime.now(UTC)
    created = 0

    for index, spec in enumerate(SEED_CASES, start=1):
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
            case_number=f"VAT-{created_at.year}-{index:05d}",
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
        created += 1

    session.commit()
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the AI E-Audit database.")
    parser.add_argument("--reset", action="store_true", help="Delete existing audit data first.")
    args = parser.parse_args()

    engine = create_engine(get_settings().sync_database_url)
    with Session(engine) as session:
        count = seed(session, reset=args.reset)

    print(f"Seeded {count} audit case(s)." if count else "Database already seeded; nothing to do.")


if __name__ == "__main__":
    main()
