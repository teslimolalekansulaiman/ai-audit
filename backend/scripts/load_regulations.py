"""Loads the regulatory corpus from ``docs/regulations``.

The same path the API takes, run from a shell: parse, validate, store, embed.
It exists because the corpus has to be reproducible - the evaluation dataset
names articles of these documents, and a benchmark scored against a differently
loaded corpus is not comparable to a previous one.

    cd backend && .venv/bin/python scripts/load_regulations.py
    cd backend && .venv/bin/python scripts/load_regulations.py --reset

The dates below are entered here, as an operator would enter them in the form.
Both instruments state their amending decrees in Hijri only; the platform
records what it is told and reports what it was not told, and it does not
convert calendars on anybody's behalf.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.llm import LLMService  # noqa: E402
from app.rag import ingestion  # noqa: E402

CORPUS = Path(__file__).resolve().parents[2] / "docs" / "regulations"

DOCUMENTS: tuple[tuple[Path, ingestion.Metadata], ...] = (
    (
        CORPUS / "vat-law-ar.pdf",
        ingestion.Metadata(
            code="VAT_LAW",
            title="نظام ضريبة القيمة المضافة (VAT Law)",
            short_title="VAT Law",
            document_type="LAW",
            authority="Kingdom of Saudi Arabia - Royal Decree",
            jurisdiction="SA",
            language="ar",
            version="M113-2020",
            authoritative_language=True,
            effective_from=date(2020, 6, 7),
            notes=(
                "Issued by Royal Decree M/113 dated 2 Dhul-Qi'dah 1438H; amended by Royal Decree "
                "M/52 dated 28 Rabi' II 1441H and Royal Order A/638 dated 15 Shawwal 1441H. "
                "effective_from is the Gregorian equivalent of the latest instrument this "
                "consolidated text incorporates, entered by the operator: the document states "
                "Hijri dates only and nothing here converts them."
            ),
        ),
    ),
    (
        CORPUS / "vat-implementing-regulations-ar.pdf",
        ingestion.Metadata(
            code="VAT_IR",
            title="اللائحة التنفيذية لنظام ضريبة القيمة المضافة (VAT Implementing Regulations)",
            short_title="VAT Implementing Regulations",
            document_type="REGULATION",
            authority="Zakat, Tax and Customs Authority (ZATCA)",
            jurisdiction="SA",
            language="ar",
            version="10",
            authoritative_language=True,
            effective_from=date(2024, 11, 19),
            notes=(
                "Tenth version, Shawwal 1446H / April 2025. Issued by GAZT Board Resolution 3839 "
                "dated 14 Dhul-Hijjah 1438H and amended by eleven later resolutions, the last "
                "being 01-06-24 dated 17 Jumada I 1446H, which the document itself dates 19 "
                "November 2024. effective_from is that date."
            ),
        ),
    ),
)


async def load(reset: bool) -> int:
    from sqlalchemy import delete

    from app.rag.models import RegulatoryDocument

    llm = LLMService()
    failures = 0

    async with SessionLocal() as session:
        if reset:
            await session.execute(delete(RegulatoryDocument))
            await session.commit()
            print("Corpus cleared.\n")

        for path, metadata in DOCUMENTS:
            if not path.exists():
                print(f"SKIPPED  {path.name}: not present in this checkout.")
                continue
            try:
                _, report = await ingestion.ingest(
                    session,
                    llm,
                    data=path.read_bytes(),
                    filename=path.name,
                    content_type="application/pdf",
                    metadata=metadata,
                )
                await session.commit()
            except ingestion.IngestionRefused as refusal:
                await session.rollback()
                failures += 1
                print(f"REFUSED  {path.name}\n         {refusal}\n")
                continue

            print(report.summary())
            for check in report.checks:
                if check.verdict.value in {"WARNING", "FAILED"}:
                    print(f"         [{check.verdict.value}] {check.name}: {check.detail}")
            print()

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Remove every loaded instrument first. Everything indexed from them goes with it.",
    )
    arguments = parser.parse_args()
    return 1 if asyncio.run(load(arguments.reset)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
