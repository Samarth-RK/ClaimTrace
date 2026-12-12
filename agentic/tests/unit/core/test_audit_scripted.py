"""Audit remediation — CORRECTNESS M-4: the scripted provider always yields to the event loop."""

import asyncio

import pytest
from test_core_providers import chat_request

from claimtrace_agent.models.llm import ChatResponse, StopReason
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep

pytestmark = pytest.mark.unit


async def test_audit_cor_m4_zero_delay_step_still_yields() -> None:
    reply = ChatResponse(stop_reason=StopReason.END_TURN, text="ok", provider="scripted", model="scripted-1")
    provider = ScriptedProvider([ScriptStep(response=reply, delay_s=0.0)])
    # a 0-delay step must still be a cancellation point, or asyncio.timeout can never fire in it
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0):
            await provider.complete(chat_request())
