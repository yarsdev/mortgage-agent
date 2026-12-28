from json import JSONDecodeError, JSONDecoder

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)


class ModelResponseError(ValueError):
    """Выбрасывается, когда ответ модели не удаётся разобрать в валидный ответ."""


class AgentAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    answer: StrictStr = Field(min_length=1)
    amounts: list[StrictInt] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    needs_human: StrictBool = False

    @field_validator("confidence", mode="before")
    @classmethod
    def _reject_bool_confidence(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("confidence must be a number between 0 and 1")
        return value


def extract_json_object(raw: str) -> dict:
    """Извлекает первый JSON-объект из текста, игнорируя текст до и после него."""
    if not isinstance(raw, str) or not raw.strip():
        raise ModelResponseError("Model response is empty; expected a JSON object")

    start = raw.find("{")
    if start == -1:
        raise ModelResponseError("Model response does not contain a JSON object")

    decoder = JSONDecoder(parse_constant=_reject_json_constant)
    try:
        parsed, _ = decoder.raw_decode(raw, start)
    except JSONDecodeError as exc:
        raise ModelResponseError(
            f"Model response contains invalid JSON: {exc.msg} at position {exc.pos}"
        ) from exc
    except ValueError as exc:
        raise ModelResponseError(f"Model response contains invalid JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ModelResponseError("Model response JSON must be an object")
    return parsed


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")


def parse_model_answer(raw: str) -> AgentAnswer:
    payload = extract_json_object(raw)
    try:
        return AgentAnswer.model_validate(payload)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'response'}: {error['msg']}"
            for error in exc.errors()
        )
        raise ModelResponseError(f"Invalid model response: {details}") from exc
