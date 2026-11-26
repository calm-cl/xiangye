"""AuthProvider 抽象与各登录方式。

本版只有本地账号（local_password）可用；手机号验证码、绑定手机号、第三方 OAuth
只保留接口与流程说明，`available()` 为 False 时界面不展示入口。

共同约束：任何 provider 成功时都必须拿回**同一把主密钥**（由 auth_account.wrapped_key
解包），因此新增登录方式不会产生第二套加密数据。
"""

from dataclasses import dataclass
from typing import Optional

from .errors import AuthError
from .service import AuthService


@dataclass(frozen=True)
class AuthOutcome:
    ok: bool
    code: str
    message: str = ""
    master_key: Optional[bytes] = None
    username: str = ""


class AuthProvider:
    id = ""
    label = ""
    implemented = False

    def available(self) -> bool:
        return self.implemented

    def begin(self, **kwargs) -> dict:
        raise AuthError("not_implemented", f"{self.label}尚未实现。")

    def complete(self, challenge: dict, secret: str) -> AuthOutcome:
        raise AuthError("not_implemented", f"{self.label}尚未实现。")


class LocalPasswordProvider(AuthProvider):
    """账号 + 密码：口令派生 KEK，解包主密钥。已经过连续失败与锁定保护。"""

    id = "local_password"
    label = "本地账号"
    implemented = True

    def __init__(self, service: AuthService):
        self.service = service

    def begin(self, **kwargs) -> dict:
        return {"provider": self.id, "username": kwargs.get("username", "")}

    def complete(self, challenge: dict, secret: str) -> AuthOutcome:
        username = (challenge or {}).get("username", "")
        key = self.service.login(username, secret or "")
        return AuthOutcome(True, "ok", master_key=key, username=username)


class PhoneCodeProvider(AuthProvider):
    """手机号验证码（仅设计）。

    流程：输入手机号 → 生成/发送 6 位挑战 → 校验通过后仍需本地 KEK 解包主密钥。
    本版没有短信网关，因此不可用；验证码不得作为唯一解包因子。
    """

    id = "phone_sms"
    label = "手机号验证码"

    def begin(self, **kwargs) -> dict:
        if not self.available():
            raise AuthError("not_implemented", "手机号登录尚未启用：本版本没有短信服务。")
        return {"provider": self.id, "phone": kwargs.get("phone", ""), "expires_in": 300}


class PhoneBindProvider(AuthProvider):
    """绑定手机号（仅设计）。

    已登录且验证当前密码后才能绑定；只写 auth_identity，不改 wrapped_key。
    """

    id = "phone_bind"
    label = "绑定手机号"

    def begin(self, **kwargs) -> dict:
        if not self.available():
            raise AuthError("not_implemented", "绑定手机号尚未启用。")
        return {"provider": self.id, "account": kwargs.get("username", "")}


class OAuthProvider(AuthProvider):
    """第三方 OAuth（仅设计）。

    桌面端用系统浏览器 + PKCE + 自定义回调；OAuth 只证明第三方身份，
    主密钥仍需本地 KEK（或对 wrapped_key 做第二层包裹）。
    """

    id = "oauth"
    label = "第三方账号"

    def begin(self, **kwargs) -> dict:
        if not self.available():
            raise AuthError("not_implemented", "第三方登录尚未启用。")
        return {"provider": self.id, "authorize_url": "", "pkce": True}


def build_providers(service: AuthService):
    return [
        LocalPasswordProvider(service),
        PhoneCodeProvider(),
        PhoneBindProvider(),
        OAuthProvider(),
    ]
