"""Retrying, where a retry could plausibly get a different answer.

The retry existed and was barely one. Three attempts in a loop with no pause
between them: a gateway briefly unavailable is unavailable for longer than the
microseconds it takes to ask three times, so all three failed and the attempts
bought the appearance of resilience and nothing else.

It also retried everything. A request the gateway rejected on its merits - a
malformed payload, an unsupported parameter, a bad key - cannot pass on the
second attempt, so asking again is the same rejection twice more, and it delays
the one reply that says what is actually wrong. Those stop on the first answer
now. A timeout and a rate limit are the exceptions: they are the two rejections
that mean *later* rather than *no*.

And the auditor is told which happened, because the two need different things
from them. A transport failure is worth their trying again in a minute. A
rejection is not, and telling them to retry one would waste their time on a
deployment fault they cannot fix from the panel.
"""

from __future__ import annotations

import httpx
import pytest

from app.ai.chat import _call_failed
from app.llm.adapters.humain import RETRY_BACKOFF_SECONDS, _tried, _worth_retrying


def _rejected(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://gateway.invalid/v1/chat/completions")
    return httpx.HTTPStatusError(
        f"{status}", request=request, response=httpx.Response(status, request=request)
    )


class TestWhatIsWorthAskingAgain:
    @pytest.mark.parametrize(
        "error",
        [
            httpx.ConnectError("refused"),
            httpx.ConnectTimeout("timed out"),
            httpx.ReadTimeout("no answer"),
            httpx.RemoteProtocolError("socket closed mid-response"),
        ],
    )
    def test_a_request_that_never_got_an_answer_is_retried(self, error: Exception) -> None:
        """The case retrying exists for. Every one of these can be a different
        answer a second later."""
        assert _worth_retrying(error)

    @pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
    def test_a_reply_meaning_later_is_retried(self, status: int) -> None:
        assert _worth_retrying(_rejected(status))

    @pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422])
    def test_a_reply_meaning_no_is_not_retried(self, status: int) -> None:
        """A judgement on this request does not change for being asked twice,
        and the waiting delays the error that names the fault."""
        assert not _worth_retrying(_rejected(status))


class TestTheErrorSaysWhatWasActuallySpent:
    def test_a_rejection_reports_one_attempt(self) -> None:
        """Reporting the configured ceiling would claim work nobody did, and send
        an operator reading it about a 400 looking for a flaky network."""
        assert _tried(_rejected(400), attempts=3) == "1 attempt"

    def test_a_transport_failure_reports_them_all(self) -> None:
        assert _tried(httpx.ConnectError("refused"), attempts=3) == "3 attempts"

    def test_one_configured_attempt_reads_as_one(self) -> None:
        assert _tried(httpx.ConnectError("refused"), attempts=1) == "1 attempt"


class TestTheWaitIsShortEnoughToBeInvisible:
    def test_the_backoff_is_under_a_second_to_begin_with(self) -> None:
        """Against a call that takes tens of seconds, and on the other side of
        the blip a restarting gateway produces."""
        assert 0 < RETRY_BACKOFF_SECONDS <= 1


class TestTheAuditorIsToldWhichHappened:
    def test_a_transport_failure_says_to_try_again(self) -> None:
        body = _call_failed("LLMRequestError")
        assert "could not get through" in body
        assert "Asking again in a minute" in body
        assert "misconfigured" in body

    def test_a_rejection_does_not_invite_a_retry(self) -> None:
        """Three attempts have already been spent; a fourth by hand is no more
        likely to pass, and this is not the auditor's fault to fix."""
        body = _call_failed("UnsupportedCapabilityError")
        assert "Asking again in a minute" not in body
        assert "deployment's trouble" in body

    def test_neither_of_them_claims_nothing_is_configured(self) -> None:
        for kind in ("LLMRequestError", "UnsupportedCapabilityError"):
            assert "no model configured" not in _call_failed(kind).lower()
