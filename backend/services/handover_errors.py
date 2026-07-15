class HandoverError(Exception):
    def __init__(self, status_code: int, code: str, message: str, context: dict | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.context = context or {}

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message, "context": self.context}


def bad_request(code: str, message: str, context: dict | None = None) -> HandoverError:
    return HandoverError(400, code, message, context)


def conflict(code: str, message: str, context: dict | None = None) -> HandoverError:
    return HandoverError(409, code, message, context)


def not_found(code: str, message: str) -> HandoverError:
    return HandoverError(404, code, message)


def unavailable(code: str, message: str) -> HandoverError:
    return HandoverError(503, code, message)


def gone(code: str, message: str) -> HandoverError:
    return HandoverError(410, code, message)
