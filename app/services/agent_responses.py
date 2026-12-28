import re
from collections.abc import Collection
from dataclasses import dataclass

from agents import Agent

from app.llm.client import AgentRunner
from app.llm.parsing import AgentAnswer, ModelResponseError, parse_model_answer

_AMOUNT_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?![\d])")
_MAX_ATTEMPTS = 2


@dataclass(frozen=True, slots=True)
class ValidatedAgentResult:
    answer: AgentAnswer | None
    needs_human: bool
    error: str | None
    needs_human_reason: str | None
    attempts: int
    raw_response: str | None


def extract_amounts_from_question(question: str) -> set[int]:
    amounts: set[int] = set()
    for match in _AMOUNT_RE.finditer(question):
        digits = re.sub(r"\D", "", match.group(1))
        if digits:
            amounts.add(int(digits))
    return amounts


async def generate_validated_answer(
    runner: AgentRunner,
    agent: Agent,
    question: str,
    *,
    allowed_amounts: Collection[int],
    confidence_threshold: float,
    max_attempts: int = _MAX_ATTEMPTS,
) -> ValidatedAgentResult:
    """Запускает модель, повторяя запрос при некорректном ответе в том же диалоге.

    После max_attempts неудачных попыток результат передаётся человеку.
    """
    messages: list[dict[str, str]] = [{"role": "user", "content": question}]
    last_error: str | None = None
    last_raw: str | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            raw = await runner.run(agent, messages)
        except Exception as exc:
            return ValidatedAgentResult(
                answer=None,
                needs_human=True,
                error=f"LLM call failed: {exc}",
                needs_human_reason="llm_error",
                attempts=attempt,
                raw_response=last_raw,
            )

        last_raw = raw
        try:
            parsed = parse_model_answer(raw)
            known_amounts = set(allowed_amounts) | extract_amounts_from_question(question)
            missing = [amount for amount in parsed.amounts if amount not in known_amounts]
            if missing:
                missing_text = ", ".join(str(amount) for amount in missing)
                raise ModelResponseError(
                    "Amounts are not present in tool results or the client question: "
                    f"{missing_text}"
                )
        except ModelResponseError as exc:
            last_error = str(exc)
            if attempt == max_attempts:
                return ValidatedAgentResult(
                    answer=None,
                    needs_human=True,
                    error=last_error,
                    needs_human_reason="invalid_model_response",
                    attempts=attempt,
                    raw_response=last_raw,
                )
            messages.append({"role": "assistant", "content": raw})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Ответ некорректен: {last_error}. "
                        "Верни только исправленный JSON-объект по схеме."
                    ),
                }
            )
            continue

        if parsed.needs_human:
            return ValidatedAgentResult(
                answer=parsed,
                needs_human=True,
                error=None,
                needs_human_reason="model_requested_human",
                attempts=attempt,
                raw_response=raw,
            )
        if parsed.confidence < confidence_threshold:
            return ValidatedAgentResult(
                answer=parsed,
                needs_human=True,
                error=None,
                needs_human_reason=(
                    f"confidence {parsed.confidence} is below threshold {confidence_threshold}"
                ),
                attempts=attempt,
                raw_response=raw,
            )
        return ValidatedAgentResult(
            answer=parsed,
            needs_human=False,
            error=None,
            needs_human_reason=None,
            attempts=attempt,
            raw_response=raw,
        )

    return ValidatedAgentResult(
        answer=None,
        needs_human=True,
        error=last_error,
        needs_human_reason="invalid_model_response",
        attempts=max_attempts,
        raw_response=last_raw,
    )
