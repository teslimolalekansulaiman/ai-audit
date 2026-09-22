"""The chat has its own role, and the reason is the guards rather than the cost.

Every other model-facing path here is trusted to have got its answer right, so
a faster model on one of them fails quietly. The chat is not trusted: the
arithmetic is recomputed in Python before the model is asked anything, and four
guards run over what comes back. A model that fabricates a figure, misdescribes
one, cites something that resolves to nothing, or names an article nobody
retrieved is caught and made to answer again.

That is what makes this the one workload where a deployment can trade capability
for speed and have the trade be a retry rather than a wrong answer an auditor
acts on - and it only holds while the chat is on a role of its own. Put it back
on AUDIT_REASONING and a deployment choosing a fast model for the chat has
chosen one for the hypotheses too, where nothing checks the result.
"""

from __future__ import annotations

import inspect

from app.ai import chat
from app.llm import ModelRole


def test_the_chat_does_not_share_the_reasoning_role() -> None:
    source = inspect.getsource(chat)
    assert "ModelRole.AUDIT_REASONING" not in source, (
        "The chat is back on AUDIT_REASONING. A deployment putting a fast model "
        "on the chat would now be putting one on the hypothesis calls, where no "
        "guard checks what comes back."
    )
    assert "ModelRole.CASE_CHAT" in source


def test_the_role_is_a_generation_role() -> None:
    """Or it is absent from every readiness report and usage breakdown."""
    from app.llm.roles import GENERATION_ROLES

    assert ModelRole.CASE_CHAT in GENERATION_ROLES


def test_the_role_can_be_pointed_at_its_own_model() -> None:
    """The variable has to reach the service, not merely be read by settings.

    Setting a per-role variable that nothing passes through computes a value and
    throws it away, which is how four of these roles spent months configurable
    in name only.
    """
    from app.llm.config import LLMSettings

    settings = LLMSettings(
        llm_target="humain",
        humain_model="humain-default",
        humain_api_key="k",
        humain_base_url="https://example.invalid",
        llm_role_case_chat_model="humain-chat",
    )
    assert settings.resolve_model(ModelRole.CASE_CHAT).model == "humain-chat"
    assert settings.resolve_model(ModelRole.AUDIT_REASONING).model == "humain-default", (
        "Pointing the chat at its own model moved another role with it."
    )
