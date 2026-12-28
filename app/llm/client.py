import asyncio
import random
from typing import Protocol

from agents import (
    Agent,
    Runner,
    set_default_openai_api,
    set_default_openai_client,
    set_tracing_disabled,
)
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

_client_configured = False


class AgentRunner(Protocol):
    async def run(self, agent: Agent, messages: list[dict[str, str]]) -> str: ...


def setup_llm() -> None:
    global _client_configured

    if _client_configured:
        return
    client = AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        timeout=settings.llm_timeout_s,
    )
    set_default_openai_client(client)
    set_default_openai_api("chat_completions")
    set_tracing_disabled(True)
    _client_configured = True


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, (APIConnectionError, APITimeoutError)):
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code == 429 or exc.status_code >= 500
    return False


class OpenAIAgentRunner:
    def __init__(self, *, max_retries: int | None = None, timeout_s: float | None = None) -> None:
        self._max_retries = max_retries
        self._timeout_s = timeout_s

    async def run(self, agent: Agent, messages: list[dict[str, str]]) -> str:
        setup_llm()
        max_retries = self._max_retries or settings.llm_max_retries
        timeout_s = self._timeout_s or settings.llm_timeout_s

        for attempt in range(1, max_retries + 1):
            try:
                result = await asyncio.wait_for(
                    Runner.run(agent, messages),
                    timeout=timeout_s,
                )
                final_output = result.final_output
                if isinstance(final_output, str):
                    return final_output
                return str(final_output)
            except Exception as ex:
                if attempt == max_retries or not _retryable(ex):
                    log.error(
                        "llm_call_failed",
                        agent=agent.name,
                        attempt=attempt,
                        error=repr(ex),
                    )
                    raise
                delay = min(2**attempt * 0.5, 8.0) * (1 + random.random() * 0.25)
                log.warning(
                    "llm_call_retry",
                    agent=agent.name,
                    attempt=attempt,
                    delay_s=round(delay, 2),
                    error=repr(ex),
                )
                await asyncio.sleep(delay)

        raise RuntimeError("LLM retry loop exited unexpectedly")


async def run_agent(agent: Agent, prompt: str) -> str:
    runner = OpenAIAgentRunner()
    return await runner.run(agent, [{"role": "user", "content": prompt}])
