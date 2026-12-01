"""Integracao com a Shopee Open Platform (API v2)."""

from .auth import ShopeeAuth, Token, TokenManager, TokenStore
from .client import ShopeeClient
from .config import Settings
from .errors import AuthError, MissingToken, ShopeeError
from .sign import make_sign, push_signature, verify_push
from .skus import SKUMap

__all__ = [
    "ShopeeAuth",
    "Token",
    "TokenManager",
    "TokenStore",
    "ShopeeClient",
    "Settings",
    "AuthError",
    "MissingToken",
    "ShopeeError",
    "make_sign",
    "push_signature",
    "verify_push",
    "SKUMap",
]

__version__ = "0.1.0"
