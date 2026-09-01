"""Who the platform records as having acted.

The rule these cover is not access control - nothing here decides whether a
caller may do a thing. It decides whose name goes in the box that says a human
took responsibility, and the failure it exists to prevent is a forgeable audit
trail: a stored row naming a colleague who never saw the case.
"""

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.identity import resolve_actor


class _Request:
    """Just enough of a request to carry headers."""

    def __init__(self, **headers: str) -> None:
        self.headers = {k.replace("_", "-"): v for k, v in headers.items()}


class TestTheVerifiedIdentityWins:
    def test_the_issuer_prefix_is_stripped(self):
        """IAP sends "accounts.google.com:someone@example.com"."""
        request = _Request(x_goog_authenticated_user_email="accounts.google.com:a@zatca.test")
        assert resolve_actor(request, Settings(dev_actor="")) == "a@zatca.test"

    def test_a_bare_address_is_taken_as_it_stands(self):
        request = _Request(x_goog_authenticated_user_email="a@zatca.test")
        assert resolve_actor(request, Settings(dev_actor="")) == "a@zatca.test"

    def test_a_development_name_never_displaces_a_verified_one(self):
        """Setting DEV_ACTOR in a deployed environment must not shadow a caller.

        Otherwise one stray environment variable attributes every action in the
        system to the same person, and nothing in the stored rows says so.
        """
        request = _Request(x_goog_authenticated_user_email="real@zatca.test")
        assert resolve_actor(request, Settings(dev_actor="local@example.invalid")) == "real@zatca.test"


class TestWithoutOne:
    def test_a_development_machine_names_the_actor_it_was_given(self):
        assert resolve_actor(_Request(), Settings(dev_actor="local@example.invalid")) == (
            "local@example.invalid"
        )

    def test_otherwise_the_request_is_refused(self):
        """The point of the module.

        A deployment that loses its identity header stops accepting sign-offs
        rather than attributing them all to a placeholder for another six
        months. Recording an unverified name is the failure; refusing is not.
        """
        with pytest.raises(HTTPException) as refusal:
            resolve_actor(_Request(), Settings(dev_actor=""))
        assert refusal.value.status_code == 401
        assert "cannot be attributed" in refusal.value.detail

    def test_an_empty_header_is_not_an_identity(self):
        with pytest.raises(HTTPException):
            resolve_actor(_Request(x_goog_authenticated_user_email="   "), Settings(dev_actor=""))


class TestTheRuleReachesTheAPI:
    """The dependency resolves before the handler, so a made-up case still
    exercises it: what is under test is whether the request is admitted at all,
    not what it would then have found."""

    _DOC = "00000000-0000-0000-0000-000000000000"

    async def test_a_verified_caller_gets_past_the_identity_check(self, client):
        response = await client.delete(
            f"/api/cases/{self._DOC}/investigation/documents/{self._DOC}",
            headers={"x-goog-authenticated-user-email": "verified@zatca.test"},
        )
        assert response.status_code != 401, response.text

    async def test_the_suite_names_its_own_actor(self, client):
        """conftest sets DEV_ACTOR, so an unheadered request still resolves.

        This is the development path, and the test states it plainly so that a
        deployment relying on it by accident is visible rather than assumed.
        """
        response = await client.delete(f"/api/cases/{self._DOC}/investigation/documents/{self._DOC}")
        assert response.status_code != 401, response.text
