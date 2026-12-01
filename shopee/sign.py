"""Assinatura das chamadas da Shopee Open Platform (API v2).

Regra oficial, sem excecao:

    base_string = partner_id + api_path + timestamp + access_token + shop_id
    sign        = HMAC_SHA256(partner_key, base_string).hexdigest()

Nos endpoints de autenticacao (`/api/v2/auth/...`) a base string nao leva
`access_token` nem `shop_id`, porque esses valores ainda nao existem ou vao no
corpo JSON. O `api_path` inclui o prefixo `/api/v2/` e nao inclui query string.

O push (webhook) usa outra assinatura: HMAC_SHA256 sobre `url|corpo_bruto`,
codificado em base64 no header `Authorization`.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from urllib.parse import urlsplit


def base_string(
    partner_id: int | str,
    api_path: str,
    timestamp: int | str,
    access_token: str = "",
    shop_id: int | str = "",
) -> str:
    """Monta a string assinada na ordem exigida pela Shopee."""
    if not api_path.startswith("/"):
        raise ValueError(f"api_path precisa comecar com '/': {api_path!r}")
    if "?" in api_path:
        raise ValueError("api_path nao pode conter query string; assine o path puro")
    return f"{partner_id}{api_path}{timestamp}{access_token}{shop_id}"


def make_sign(
    partner_id: int | str,
    api_path: str,
    partner_key: str,
    timestamp: int | str | None = None,
    access_token: str = "",
    shop_id: int | str = "",
) -> tuple[int, str]:
    """Devolve `(timestamp, sign)` prontos para entrar na query."""
    if not partner_key:
        raise ValueError("partner_key vazio: defina SHOPEE_PARTNER_KEY")
    ts = int(time.time()) if timestamp is None else int(timestamp)
    raw = base_string(partner_id, api_path, ts, access_token, shop_id)
    digest = hmac.new(
        partner_key.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return ts, digest


def push_base_string(callback_url: str, raw_body: bytes) -> bytes:
    """String assinada do push: URL completa (com query) + '|' + corpo bruto."""
    return callback_url.encode("utf-8") + b"|" + raw_body


def push_signature(callback_url: str, raw_body: bytes, partner_key: str) -> str:
    """Assinatura base64 do push, no formato enviado no header Authorization."""
    import base64

    digest = hmac.new(
        partner_key.encode("utf-8"),
        push_base_string(callback_url, raw_body),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_push(
    callback_url: str,
    raw_body: bytes,
    partner_key: str,
    received_signature: str,
) -> bool:
    """Compara em tempo constante. URL usa o caminho publico e o query string."""
    if not partner_key or not received_signature:
        return False
    expected = push_signature(callback_url, raw_body, partner_key)
    return hmac.compare_digest(expected, received_signature.strip())


def canonical_callback_url(base_url: str, raw_path: str = "", query: str = "") -> str:
    """Reconstroi a URL assinada pela Shopee a partir do request recebido.

    A Shopee assina exatamente a URL cadastrada no console. Atras de proxy o
    `Host` pode vir reescrito, por isso `SHOPEE_CALLBACK_URL` tem prioridade.
    """
    if base_url:
        return base_url.rstrip("/") + (f"?{query}" if query else "")
    parts = urlsplit(raw_path)
    effective_query = query or parts.query
    url = f"{parts.scheme}://{parts.netloc}{parts.path}"
    return url + (f"?{effective_query}" if effective_query else "")


@dataclass(frozen=True)
class PushPayload:
    """Corpo do push, ja validado em assinatura."""

    code: int
    shop_id: int
    timestamp: int
    data: dict

    @property
    def order_sn(self) -> str:
        return str(self.data.get("ordersn", ""))

    @property
    def status(self) -> str:
        return str(self.data.get("status", ""))
