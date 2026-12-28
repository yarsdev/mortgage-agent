import asyncio
import json

import pytest
from agents import Agent

from app.llm.parsing import ModelResponseError, parse_model_answer
from app.services.agent_responses import (
    extract_amounts_from_question,
    generate_validated_answer,
)


class FakeRunner:
    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[list[dict[str, str]]] = []

    async def run(self, agent: object, messages: list[dict[str, str]]) -> str:
        self.calls.append([dict(message) for message in messages])
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


AGENT = Agent(name="test-agent")


def _valid_raw(
    *,
    answer: str = "ok",
    amounts: list[int] | None = None,
    confidence: float = 0.9,
    needs_human: bool = False,
) -> str:
    return json.dumps(
        {
            "answer": answer,
            "amounts": amounts or [],
            "confidence": confidence,
            "needs_human": needs_human,
        },
        ensure_ascii=False,
    )


def test_parse_json_object_with_text_before_and_after() -> None:
    raw = f"Вот ответ модели: {_valid_raw(answer='Платёж')} Спасибо за обращение."
    parsed = parse_model_answer(raw)

    assert parsed.answer == "Платёж"
    assert parsed.confidence == 0.9


def test_parse_json_object_allows_braces_in_strings() -> None:
    raw = 'prefix {"answer": "a } b", "amounts": [1], "confidence": 1, "needs_human": false} suffix'
    parsed = parse_model_answer(raw)

    assert parsed.answer == "a } b"
    assert parsed.amounts == [1]


@pytest.mark.parametrize(
    ("raw", "expected_message"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("просто текст без json", "does not contain a JSON object"),
        ('{"answer": "ok"', "invalid JSON"),
        ('{"answer": "ok", }', "invalid JSON"),
        ('{"answer": 1, "amounts": [], "confidence": 0.5}', "Invalid model response"),
        ('{"answer": "ok", "amounts": [1.5], "confidence": 0.5}', "Invalid model response"),
        ('{"answer": "ok", "amounts": [], "confidence": true}', "Invalid model response"),
        ('{"answer": "ok", "amounts": [], "confidence": 1.5}', "Invalid model response"),
        ('{"answer": "ok", "amounts": [], "confidence": NaN}', "invalid JSON"),
        (
            '{"answer": "ok", "amounts": [], "confidence": 0.5, "extra": 1}',
            "Invalid model response",
        ),
    ],
)
def test_parse_model_answer_reports_clear_error_on_garbage(
    raw: str, expected_message: str
) -> None:
    with pytest.raises(ModelResponseError, match=expected_message):
        parse_model_answer(raw)


def test_extract_amounts_from_question() -> None:
    assert extract_amounts_from_question("Кредит 5 000 000 рублей, платёж 5505431") == {
        5_000_000,
        5_505_431,
    }


def test_amount_mismatch_is_returned_to_model_in_same_dialog() -> None:
    bad_raw = f"Текст до {_valid_raw(amounts=[999], confidence=0.9)} Текст после"
    good_raw = _valid_raw(amounts=[500_000_000], confidence=0.8)
    runner = FakeRunner([bad_raw, good_raw])

    result = asyncio.run(
        generate_validated_answer(
            runner,
            AGENT,
            "Сумма кредита 500000000",
            allowed_amounts=set(),
            confidence_threshold=0.7,
        )
    )

    assert result.answer is not None
    assert result.answer.amounts == [500_000_000]
    assert result.needs_human is False
    assert result.attempts == 2
    assert len(runner.calls) == 2
    first_dialog, second_dialog = runner.calls
    assert len(first_dialog) == 1
    assert len(second_dialog) == 3
    assert second_dialog[1] == {"role": "assistant", "content": bad_raw}
    assert second_dialog[2]["role"] == "user"
    assert "999" in second_dialog[2]["content"]


def test_amount_from_tool_results_is_allowed() -> None:
    runner = FakeRunner([_valid_raw(amounts=[123_456], confidence=0.9)])

    result = asyncio.run(
        generate_validated_answer(
            runner,
            AGENT,
            "Какой платёж?",
            allowed_amounts={123_456},
            confidence_threshold=0.7,
        )
    )

    assert result.answer is not None
    assert result.needs_human is False
    assert result.attempts == 1


def test_after_two_invalid_attempts_goes_to_human() -> None:
    runner = FakeRunner(["мусор", '{"answer": "ok", "amounts": [], "confidence": 2}'])

    result = asyncio.run(
        generate_validated_answer(
            runner,
            AGENT,
            "вопрос",
            allowed_amounts=set(),
            confidence_threshold=0.7,
        )
    )

    assert result.answer is None
    assert result.needs_human is True
    assert result.needs_human_reason == "invalid_model_response"
    assert result.error is not None
    assert result.attempts == 2
    assert len(runner.calls) == 2


def test_low_confidence_marks_needs_human() -> None:
    runner = FakeRunner([_valid_raw(confidence=0.4)])

    result = asyncio.run(
        generate_validated_answer(
            runner,
            AGENT,
            "вопрос",
            allowed_amounts=set(),
            confidence_threshold=0.7,
        )
    )

    assert result.answer is not None
    assert result.needs_human is True
    assert "below threshold" in (result.needs_human_reason or "")
    assert len(runner.calls) == 1


def test_model_can_request_human() -> None:
    runner = FakeRunner([_valid_raw(confidence=0.99, needs_human=True)])

    result = asyncio.run(
        generate_validated_answer(
            runner,
            AGENT,
            "вопрос",
            allowed_amounts=set(),
            confidence_threshold=0.7,
        )
    )

    assert result.needs_human is True
    assert result.needs_human_reason == "model_requested_human"


def test_runner_exception_goes_to_human() -> None:
    runner = FakeRunner([RuntimeError("connection refused")])

    result = asyncio.run(
        generate_validated_answer(
            runner,
            AGENT,
            "вопрос",
            allowed_amounts=set(),
            confidence_threshold=0.7,
        )
    )

    assert result.needs_human is True
    assert result.needs_human_reason == "llm_error"
    assert "connection refused" in (result.error or "")
