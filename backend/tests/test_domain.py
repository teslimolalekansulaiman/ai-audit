"""Unit tests for the KSA identifier rules and case numbering."""

import pytest

from app.domain.case_number import is_valid_case_number, next_case_number
from app.domain.gastat import ACTIVITIES, ACTIVITIES_BY_CODE, SECTIONS, unknown_codes
from app.domain.ksa import (
    ValidationError,
    format_tin,
    format_vat_number,
    parse_vat_number,
    validate_ksa_phone,
    validate_tin,
    validate_vat_number,
    vat_number_from_tin,
)


class TestTin:
    def test_accepts_valid_tin(self):
        assert validate_tin("3001472589") == "3001472589"

    def test_strips_separators(self):
        assert validate_tin("300 147 2589") == "3001472589"

    @pytest.mark.parametrize(
        "value,message",
        [
            ("", "required"),
            ("300147258", "exactly 10 digits"),
            ("30014725899", "exactly 10 digits"),
            ("1001472589", "must start with 3"),
        ],
    )
    def test_rejects_invalid_tin(self, value, message):
        with pytest.raises(ValidationError, match=message):
            validate_tin(value)


class TestVatNumber:
    def test_accepts_valid_vat(self):
        assert validate_vat_number("300147258900103") == "300147258900103"

    def test_derives_from_tin(self):
        assert vat_number_from_tin("3001472589") == "300147258900103"
        assert vat_number_from_tin("3001472589", "004") == "300147258900403"

    def test_branch_is_zero_padded(self):
        assert vat_number_from_tin("3001472589", "7") == "300147258900703"

    def test_every_vat_starts_and_ends_with_three(self):
        vat = vat_number_from_tin("3987654321", "012")
        assert vat.startswith("3") and vat.endswith("3") and len(vat) == 15

    def test_parses_segments(self):
        assert parse_vat_number("300147258900403") == {
            "tin": "3001472589",
            "branch": "004",
            "tax_type": "03",
        }

    @pytest.mark.parametrize(
        "value,message",
        [
            ("", "required"),
            ("30014725890010", "exactly 15 digits"),
            ("100147258900103", "must start with 3"),
            ("300147258900104", "must end with 03"),
        ],
    )
    def test_rejects_invalid_vat(self, value, message):
        with pytest.raises(ValidationError, match=message):
            validate_vat_number(value)

    def test_rejects_vat_that_does_not_match_tin(self):
        with pytest.raises(ValidationError, match="must match the taxpayer TIN"):
            validate_vat_number("300147258900103", tin="3999999999")

    def test_accepts_vat_matching_tin(self):
        assert validate_vat_number("300147258900103", tin="3001472589")


class TestFormatting:
    def test_formats_tin_and_vat(self):
        assert format_tin("3001472589") == "300 147 2589"
        assert format_vat_number("300147258900103") == "300 1472 5890 0103"

    def test_leaves_malformed_values_alone(self):
        assert format_tin("abc") == "abc"


class TestPhone:
    @pytest.mark.parametrize(
        "value", ["+966501234567", "966501234567", "0501234567", "05 0123 4567", "+966 50 123 4567"]
    )
    def test_accepts_ksa_mobiles(self, value):
        assert validate_ksa_phone(value) == "+966501234567"

    @pytest.mark.parametrize("value", ["", "12345", "+14155552671", "0401234567"])
    def test_rejects_non_ksa_mobiles(self, value):
        with pytest.raises(ValidationError):
            validate_ksa_phone(value)


class TestCaseNumber:
    def test_allocates_next_in_year(self):
        assert next_case_number(["VAT-2026-00001", "VAT-2026-00009"], 2026) == "VAT-2026-00010"

    def test_ignores_other_years(self):
        assert next_case_number(["VAT-2025-00500"], 2026) == "VAT-2026-00001"

    def test_starts_at_one_when_empty(self):
        assert next_case_number([], 2026) == "VAT-2026-00001"

    @pytest.mark.parametrize("value", ["VAT-2026-00001", "vat-2026-00001"])
    def test_accepts_valid_format(self, value):
        assert is_valid_case_number(value)

    @pytest.mark.parametrize("value", ["", "VAT-2026-1", "ZAKAT-2026-00001", "VAT-26-00001"])
    def test_rejects_invalid_format(self, value):
        assert not is_valid_case_number(value)


class TestGastat:
    def test_catalogue_is_populated(self):
        assert len(SECTIONS) == 21
        assert len(ACTIVITIES) == 87

    def test_gambling_division_excluded(self):
        """Division 92 is prohibited in KSA and must not be offered."""
        assert "92" not in ACTIVITIES_BY_CODE

    def test_every_activity_belongs_to_a_known_section(self):
        assert all(activity.section in SECTIONS for activity in ACTIVITIES)

    def test_reports_unknown_codes(self):
        assert unknown_codes(["46", "99", "AB"]) == ["AB"]


class TestTheUploadLimitIsOneNumber:
    """The proxy must not refuse a file the application would accept.

    nginx defaults to one megabyte. The application accepts ten. Between those
    two numbers sits an ordinary purchase register, refused at the proxy with a
    413 that the screen reports as a problem with the file - and no amount of
    reading the application's own limit explains it, because the request never
    arrived. Two places state this limit, so a test holds them together.
    """

    @staticmethod
    def _proxy_limit() -> int:
        import re
        from pathlib import Path

        # The template, because that is now the single home of the proxy config:
        # it is rendered into conf.d at container start so one image can serve
        # any environment. A test pointed at a rendered copy would be testing
        # whichever environment happened to produce it.
        conf = (
            Path(__file__).resolve().parents[2]
            / "frontend"
            / "templates"
            / "default.conf.template"
        )
        found = re.search(r"client_max_body_size\s+(\d+)([kmg])?;", conf.read_text(), re.I)
        assert found, f"{conf.name} sets no client_max_body_size, so the proxy allows 1 MB"
        scale = {"k": 1024, "m": 1024**2, "g": 1024**3}
        return int(found.group(1)) * scale.get((found.group(2) or "").lower(), 1)

    def test_the_proxy_allows_what_the_application_accepts(self):
        from app.domain.spreadsheet import MAX_UPLOAD_BYTES

        assert self._proxy_limit() >= MAX_UPLOAD_BYTES
