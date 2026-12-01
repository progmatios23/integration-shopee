"""Configuracao lida do ambiente. Nenhum segredo tem valor padrao."""

from __future__ import annotations

import os
from dataclasses import dataclass

PARTNER_HOST = "https://partner.shopeemobile.com"
SANDBOX_HOST = "https://partner.test-stable.shopeemobile.com"

TOKEN_URL = "/api/v2/auth/access_token/get"


def _int(value: str | None) -> int | None:
    if value is None or value.strip() == "":
        return None
    return int(value)


@dataclass(frozen=True)
class Settings:
    partner_id: int | None = None
    partner_key: str = ""
    shop_id: int | None = None
    refresh_token: str = ""
    access_token: str = ""
    host: str = PARTNER_HOST
    token_path: str = ".shopee-tokens.json"
    sku_map_path: str = "skus.json"
    callback_url: str = ""
    webhook_path_secret: str = ""
    timeout: float = 20.0

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        host = env.get("SHOPEE_HOST", "").strip() or PARTNER_HOST
        if env.get("SHOPEE_SANDBOX", "").lower() in {"1", "true", "yes"}:
            host = SANDBOX_HOST
        return cls(
            partner_id=_int(env.get("SHOPEE_PARTNER_ID")),
            partner_key=env.get("SHOPEE_PARTNER_KEY", ""),
            shop_id=_int(env.get("SHOPEE_SHOP_ID")),
            refresh_token=env.get("SHOPEE_REFRESH_TOKEN", ""),
            access_token=env.get("SHOPEE_ACCESS_TOKEN", ""),
            host=host.rstrip("/"),
            token_path=env.get("SHOPEE_TOKEN_PATH", ".shopee-tokens.json"),
            sku_map_path=env.get("SHOPEE_SKU_MAP_PATH", "skus.json"),
            callback_url=env.get("SHOPEE_CALLBACK_URL", ""),
            webhook_path_secret=env.get("SHOPEE_WEBHOOK_PATH_SECRET", ""),
            timeout=float(env.get("SHOPEE_TIMEOUT", "20") or 20),
        )

    def require_partner(self) -> None:
        missing = [
            name
            for name, value in (
                ("SHOPEE_PARTNER_ID", self.partner_id),
                ("SHOPEE_PARTNER_KEY", self.partner_key),
            )
            if not value
        ]
        if missing:
            raise ValueError("faltam variaveis de ambiente: " + ", ".join(missing))

    def require_shop(self) -> None:
        self.require_partner()
        missing = [
            name
            for name, value in (
                ("SHOPEE_SHOP_ID", self.shop_id),
                ("SHOPEE_REFRESH_TOKEN", self.refresh_token),
            )
            if not value
        ]
        if missing:
            raise ValueError("faltam variaveis de ambiente: " + ", ".join(missing))
