"""认证失败的可读错误。UI 只消费 code / message / retry_after_ms。"""


class AuthError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        retry_after_ms: int = 0,
        remaining: int = 0,
        detail: str = "",
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after_ms = int(retry_after_ms)
        self.remaining = int(remaining)
        self.detail = detail
