from __future__ import annotations

import json
import time

import httpx
import pytest

from shopee.auth import Token, TokenStore
from shopee.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        partner_id=2001234,
        partner_key="testsecret",
        shop_id=67890,
        refresh_token="refresh-abc",
        token_path=str(tmp_path / "tokens.json"),
        sku_map_path=str(tmp_path / "skus.json"),
    )


@pytest.fixture
def valid_token():
    return Token(
        access_token="access-abc",
        refresh_token="refresh-abc",
        expires_at=time.time() + 3600,
        shop_id=67890,
    )


@pytest.fixture
def http():
    with httpx.Client(timeout=5) as client:
        yield client


@pytest.fixture
def sku_file(tmp_path):
    path = tmp_path / "skus.json"
    path.write_text(
        json.dumps(
            {
                "CAMISETA-PRETA-M": {"item_id": 2710000001, "model_id": 0},
                "CANECA-300ML": {"item_id": 2710000002, "model_id": 9820000001},
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def stored_token(settings, valid_token):
    TokenStore(settings.token_path).save(valid_token)
    return valid_token
