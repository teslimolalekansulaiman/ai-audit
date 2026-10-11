"""A drafted audit case, for an auditor to review before saving.

The model writes the parts that are judgement - a plausible trading name, the
sector it would be registered under, its size, and the risk indicator that would
raise a case against it. It writes none of the identifiers: a TIN, a VAT number,
a phone and an email have structural rules, and a model that invents them
produces values the form then rejects. Those are built here, in Python, from the
same rules the validators enforce.

Everything the model does return is checked against the catalogues before it
reaches the auditor: an activity code that is not a GASTAT division is dropped,
and a size that is not one of the three is replaced. A draft is a starting point
on a form, not a finding, and it is labelled as such wherever it is shown.
"""

import logging
import random
from dataclasses import dataclass, field

from ..domain.gastat import ACTIVITIES, ACTIVITIES_BY_CODE
from ..domain.status import TaxpayerSize
from .agents import CaseDraftAgent
from .parsing import parse_object

logger = logging.getLogger(__name__)

#: Kept small so the prompt stays cheap: the model picks from the divisions an
#: audited trader plausibly registers under, not the whole ISIC catalogue.
_OFFERED_DIVISIONS = (
    "10",
    "23",
    "25",
    "41",
    "42",
    "43",
    "45",
    "46",
    "47",
    "49",
    "52",
    "55",
    "56",
    "62",
    "68",
    "71",
    "77",
    "82",
)

_SEEDS = (
    "a wholesaler with a high input-VAT ratio",
    "a contractor whose output tax fell while turnover held",
    "a retailer with repeated nil returns",
    "a transport operator with zero-rated export claims",
    "a services firm with related-party invoicing",
    "a manufacturer carrying an unusual credit balance",
)


@dataclass(frozen=True, slots=True)
class CaseDraft:
    """What the form should be filled with, and whether a model wrote it."""

    drafted: bool
    #: Set when nothing was drafted, and shown to the auditor as-is.
    reason: str | None = None
    name: str = ""
    address: str = ""
    activity_codes: list[str] = field(default_factory=list)
    size: str = ""
    tin: str = ""
    vat_number: str = ""
    phone: str = ""
    email: str = ""
    creation_reason: str = ""
    audited_before: bool = False
    previous_findings: str = ""


def _identifiers(name: str, rng: random.Random) -> tuple[str, str, str, str]:
    """A TIN, the VAT number derived from it, a mobile and a mailbox.

    Built rather than asked for: each has a rule the form enforces, and the
    VAT number must carry the TIN in its first ten digits.
    """
    tin = "3" + "".join(str(rng.randint(0, 9)) for _ in range(9))
    vat_number = f"{tin}00103"
    phone = "+9665" + "".join(str(rng.randint(0, 9)) for _ in range(8))
    slug = "".join(ch for ch in name.lower() if ch.isalnum())[:18] or "taxpayer"
    return tin, vat_number, phone, f"tax@{slug}.com.sa"


def _clean_codes(value: object) -> list[str]:
    """Keeps only real GASTAT divisions, in the order given, without repeats."""
    items = value if isinstance(value, list) else []
    out: list[str] = []
    for item in items:
        code = str(item).strip()
        if code in ACTIVITIES_BY_CODE and code not in out:
            out.append(code)
    return out[:3]


def _clean_size(value: object) -> str:
    text = str(value or "").strip().upper()
    return text if text in {member.value for member in TaxpayerSize} else TaxpayerSize.MEDIUM.value


async def draft_case(agent: CaseDraftAgent, *, seed: int | None = None) -> CaseDraft:
    """Asks the configured model for a draft, and validates what comes back."""
    rng = random.Random(seed)
    catalogue = "\n".join(
        f"{code} - {ACTIVITIES_BY_CODE[code].label}"
        for code in _OFFERED_DIVISIONS
        if code in ACTIVITIES_BY_CODE
    ) or "\n".join(f"{a.code} - {a.label}" for a in ACTIVITIES[:20])

    try:
        text = await agent.run(
            activities=catalogue,
            sizes=", ".join(member.value for member in TaxpayerSize),
            seed=rng.choice(_SEEDS),
        )
    except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
        # The type, never the message. A gateway's error text can quote the
        # request back, and rule 7 keeps that out of a log; the type alone
        # separates a gateway that refused from one that was not there, which
        # is the distinction an operator is actually trying to make.
        #
        # It is said on the form as well as in the log because this failure
        # used to be recorded nowhere at all: the auditor was told the model
        # could not be reached and there was no reference, no type and no line
        # to look up, so "the gateway is down" and "the key was rejected"
        # arrived as the same sentence. Naming it where the auditor already is
        # means they can report the cause without anybody reading a log.
        kind = type(error).__name__
        logger.warning("The case draft could not be run: %s", kind)
        return CaseDraft(
            drafted=False,
            reason=f"The model could not be reached ({kind}). Fill the form by hand.",
        )

    payload = parse_object(text)
    if payload is None or payload.get("stand_in"):
        # The offline stand-in says so rather than pretending: a fabricated
        # taxpayer that looks model-written would be indistinguishable from one.
        return CaseDraft(
            drafted=False,
            reason=(
                "No model is configured, so there is nothing to draft with. "
                "Set a model target to use auto-fill, or fill the form by hand."
            ),
        )

    name = str(payload.get("name") or "").strip()[:255]
    if not name:
        return CaseDraft(drafted=False, reason="The model returned no taxpayer name. Fill the form by hand.")

    tin, vat_number, phone, email = _identifiers(name, rng)
    audited_before = bool(payload.get("audited_before"))
    return CaseDraft(
        drafted=True,
        name=name,
        address=str(payload.get("address") or "").strip()[:500],
        activity_codes=_clean_codes(payload.get("activity_codes")),
        size=_clean_size(payload.get("size")),
        tin=tin,
        vat_number=vat_number,
        phone=phone,
        email=email,
        creation_reason=str(payload.get("creation_reason") or "").strip()[:2000],
        audited_before=audited_before,
        previous_findings=(
            str(payload.get("previous_findings") or "").strip()[:2000] if audited_before else ""
        ),
    )
