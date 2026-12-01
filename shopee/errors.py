"""Erros tipados da integracao."""

from __future__ import annotations


class ShopeeError(RuntimeError):
    """Erro devolvido pela API (campo `error` preenchido ou HTTP >= 400)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "",
        request_id: str = "",
        status_code: int | None = None,
        payload: dict | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.request_id = request_id
        self.status_code = status_code
        self.payload = payload or {}

    @property
    def rate_limited(self) -> bool:
        text = f"{self.code} {self}".lower()
        return (
            self.status_code == 429
            or "rate_limit" in text
            or "too_many" in text
            or "frequency" in text
        )

    def __str__(self) -> str:  # pragma: no cover - formato de log
        parts = [super().__str__()]
        if self.code:
            parts.append(f"code={self.code}")
        if self.request_id:
            parts.append(f"request_id={self.request_id}")
        if self.status_code:
            parts.append(f"http={self.status_code}")
        return " | ".join(parts)


class AuthError(ShopeeError):
    """Falha ao trocar ou renovar token."""


class MissingToken(RuntimeError):
    """Sem refresh token: rode o fluxo de autorizacao da loja."""


class SKUNotFound(KeyError):
    """SKU sem item_id mapeado."""
