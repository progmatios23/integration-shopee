"""Access token da Shopee: troca por codigo, refresh e cache em disco.

A Shopee entrega `access_token` com validade de 4 horas e `refresh_token` que
expira em 30 dias. O refresh roda quando faltam menos de 5 minutos, para nao
perder a chamada no meio de um sync longo.

O cache fica em JSON com permissao 0600 e guarda `expires_at` absoluto. Se o
processo cair, a proxima execucao reaproveita o token ate ele vencer.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import httpx

from .config import TOKEN_URL, Settings
from .errors import AuthError, MissingToken
from .sign import make_sign

ACCESS_TTL = 4 * 60 * 60
REFRESH_MARGIN = 300.0


@dataclass
class Token:
    access_token: str
    refresh_token: str
    expires_at: float
    shop_id: int | None = None

    def expires_in(self, now: float | None = None) -> float:
        return self.expires_at - (time.time() if now is None else now)

    def expiring(self, margin: float = REFRESH_MARGIN, now: float | None = None) -> bool:
        return self.expires_in(now) <= margin


class TokenStore:
    """JSON em disco, 0600, sem log do conteudo."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> Token | None:
        if not self.path.exists():
            return None
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return Token(
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token", ""),
            expires_at=float(data.get("expires_at", 0)),
            shop_id=data.get("shop_id"),
        )

    def save(self, token: Token) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(asdict(token), indent=2), encoding="utf-8")
        os.chmod(self.path, 0o600)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


class ShopeeAuth:
    def __init__(
        self,
        settings: Settings,
        http: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.settings = settings
        self.http = http or httpx.Client(timeout=settings.timeout)
        self.clock = clock

    def refresh(self, refresh_token: str, shop_id: int | None = None) -> Token:
        shop = shop_id or self.settings.shop_id
        if not refresh_token:
            raise MissingToken("refresh token vazio")
        if not shop:
            raise MissingToken("SHOPEE_SHOP_ID ausente")
        self.settings.require_partner()

        ts, sign = make_sign(
            self.settings.partner_id,  # type: ignore[arg-type]
            TOKEN_URL,
            self.settings.partner_key,
            timestamp=int(self.clock()),
        )
        response = self.http.post(
            self.settings.host + TOKEN_URL,
            params={
                "partner_id": self.settings.partner_id,
                "timestamp": ts,
                "sign": sign,
            },
            json={
                "refresh_token": refresh_token,
                "partner_id": self.settings.partner_id,
                "shop_id": shop,
            },
        )
        body = _json_or_error(response, "refresh")
        return self._token_from(body, refresh_token, int(shop))

    def _token_from(self, body: dict, old_refresh: str, shop_id: int) -> Token:
        if not body.get("access_token"):
            raise AuthError(
                f"resposta sem access_token: {body.get('message') or body}",
                code=str(body.get("error", "")),
                request_id=str(body.get("request_id", "")),
            )
        expires_in = int(body.get("expire_in") or body.get("expires_in") or ACCESS_TTL)
        return Token(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token") or old_refresh,
            expires_at=self.clock() + expires_in,
            shop_id=body.get("shop_id") or shop_id,
        )


def _json_or_error(response: httpx.Response, stage: str) -> dict:
    try:
        body = response.json()
    except ValueError:
        raise AuthError(
            f"{stage}: resposta nao e JSON (HTTP {response.status_code})",
            status_code=response.status_code,
        ) from None
    if response.status_code >= 400 or body.get("error"):
        raise AuthError(
            f"{stage}: {body.get('error') or 'HTTP ' + str(response.status_code)} "
            f"{body.get('message', '')}".strip(),
            code=str(body.get("error", "")),
            request_id=str(body.get("request_id", "")),
            status_code=response.status_code,
            payload=body,
        )
    return body


class TokenManager:
    """Entrega access_token valido; renova e grava quando esta perto de vencer."""

    def __init__(
        self,
        settings: Settings,
        store: TokenStore | None = None,
        auth: ShopeeAuth | None = None,
        http: httpx.Client | None = None,
    ):
        self.settings = settings
        self.http = http or httpx.Client(timeout=settings.timeout)
        self.store = store or TokenStore(settings.token_path)
        self.auth = auth or ShopeeAuth(settings, self.http)

    def current(self) -> Token | None:
        token = self.store.load()
        if token is not None and token.access_token:
            return token
        if self.settings.refresh_token:
            return Token(
                access_token="",
                refresh_token=self.settings.refresh_token,
                expires_at=0.0,
                shop_id=self.settings.shop_id,
            )
        return None

    def access_token(self) -> tuple[str, Token]:
        token = self.current()
        if token is None:
            raise MissingToken(
                "sem token: defina SHOPEE_REFRESH_TOKEN e SHOPEE_SHOP_ID "
                "(ou rode a autorizacao da loja e salve o refresh token)"
            )
        if not token.access_token or token.expiring():
            if not token.refresh_token:
                raise MissingToken("token expirado e sem refresh_token salvo")
            token = self.auth.refresh(token.refresh_token, token.shop_id)
            self.store.save(token)
        return token.access_token, token
