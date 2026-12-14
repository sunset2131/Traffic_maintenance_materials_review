"""Business code can select a purpose and text only."""
from services.ai_execution import execute_model_request, remaining, request_deadline
from services.aios_client import ModelRequestError, strict_json


def create_chat_completion(*, messages, purpose, attempt=1, deadline=None):
    if purpose.startswith("extract:"):
        purpose = "extract"
    return execute_model_request(messages, purpose=purpose, deadline=deadline)


def validated_request(send, purpose, messages, validate, attempts):
    """Only completed, invalid business JSON permits another fresh session."""
    end = request_deadline()
    for attempt in range(1, attempts+1):
        if attempt > 1 and remaining(end) < 1:
            raise ModelRequestError("BUDGET_EXHAUSTED")
        try:
            response = send(messages=messages, purpose=purpose, attempt=attempt, deadline=end)
        except ModelRequestError:
            raise
        except Exception:
            raise ModelRequestError() from None
        try:
            data = strict_json(response.choices[0].message.content)
            if not isinstance(data, dict):
                raise ValueError
            return validate(data)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            continue
    raise ModelRequestError("AI_INVALID_OUTPUT")
