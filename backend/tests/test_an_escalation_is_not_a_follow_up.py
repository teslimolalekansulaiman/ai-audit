"""The ladder's letters are filed as what they are, not all as follow-ups.

Every rung was a FOLLOW_UP_REQUEST, which was honest when the standard had two
rungs and they genuinely were the same letter twice. With five they are not: the
third quotes the obligation to cooperate and says what happens if nothing
arrives, and the last two are addressed past the correspondence to the finance
officer and the chief executive.

The kinds exist for the sent list rather than for the composer. An auditor or a
manager asking "how far has this gone" is asking whether anybody wrote to the
chief executive, and a timeline showing five letters all headed "follow-up on
information request" cannot answer that.
"""

import pytest

from app.investigation import service
from app.investigation.enums import CHASING_KINDS, REQUEST_KINDS, CorrespondenceType
from app.investigation.sla import Tone

pytestmark = pytest.mark.usefixtures("clean_tables")


class TestWhatEachToneIsFiledAs:
    """The tone decides both how the letter reads and how it is filed, so the
    two cannot disagree - a letter that reads as an escalation and files as a
    follow-up is findable under neither heading anybody looks for."""

    @pytest.mark.parametrize(
        ("tone", "kind"),
        [
            (Tone.GENTLE, CorrespondenceType.FOLLOW_UP_REQUEST),
            (Tone.ESCALATION, CorrespondenceType.ESCALATION),
            (Tone.EXECUTIVE, CorrespondenceType.EXECUTIVE_ESCALATION),
        ],
    )
    def test_a_rung_files_under_its_tone(self, tone, kind):
        assert service._kind_for(tone) is kind

    def test_every_tone_has_a_kind(self):
        """A tone with no entry would silently file as a follow-up, which is the
        drift this mapping exists to prevent rather than to demonstrate."""
        assert set(service._KIND_FOR_TONE) == set(Tone)


class TestTheVocabularyCannotDrift:
    """Three places read the labels with ``[]``: the sent list, the event log
    and the letter framing. A kind added without one does not degrade - it
    raises, on the first letter of that kind anybody drafts. That is how the
    escalation kinds were added and the first draft of the third rung failed."""

    def test_every_kind_has_a_label(self):
        assert set(service.CORRESPONDENCE_LABELS) == set(CorrespondenceType)

    def test_no_two_kinds_share_a_label(self):
        labels = list(service.CORRESPONDENCE_LABELS.values())
        assert len(labels) == len(set(labels))


class TestWhichPopulationEachKindBelongsTo:
    def test_an_escalation_carries_asks_like_every_other_request_letter(self):
        """It restates the same outstanding items. Left out of the population
        the completeness check reads asks from, the items an escalation chased
        would be invisible to the layer that counts what was asked for."""
        assert CorrespondenceType.ESCALATION in REQUEST_KINDS
        assert CorrespondenceType.EXECUTIVE_ESCALATION in REQUEST_KINDS

    def test_and_chases_rather_than_asking_for_something_new(self):
        assert set(CHASING_KINDS) == {
            CorrespondenceType.FOLLOW_UP_REQUEST,
            CorrespondenceType.ESCALATION,
            CorrespondenceType.EXECUTIVE_ESCALATION,
        }

    def test_a_chase_is_a_request_letter_and_not_the_other_way_round(self):
        assert set(CHASING_KINDS) < set(REQUEST_KINDS)

    def test_an_opening_request_is_not_a_chase(self):
        """It asks for something nobody has been asked for. Treating it as a
        chase would attach it to a request it was meant to open."""
        assert CorrespondenceType.INFORMATION_REQUEST not in CHASING_KINDS
        assert CorrespondenceType.ADDITIONAL_REQUEST not in CHASING_KINDS

    def test_what_the_taxpayer_sent_is_in_neither(self):
        assert CorrespondenceType.TAXPAYER_REPLY not in REQUEST_KINDS
        assert CorrespondenceType.TAXPAYER_REPLY not in CHASING_KINDS
        assert CorrespondenceType.TAXPAYER_REPLY.inbound
