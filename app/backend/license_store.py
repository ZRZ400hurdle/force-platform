"""HTTP gate exception helper (quota/credit paywall removed for unlimited hardware-bundled use)."""


class GateError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.payload = dict(code=code, error=message)
