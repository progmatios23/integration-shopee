from __future__ import annotations

import json
import os
import stat

import httpx
import pytest
import respx

from shopee.auth import ACCESS_TTL, ShopeeAuth, Token, TokenManager, TokenStore
from shopee.config import TOKEN_URL, Settings
from shopee.errors import AuthError, MissingToken
from shopee.sign import make_sign


def test_token_expira_em_quatro_horas(settings):
    auth = ShopeeAuth(settings, clock=lambda: 1000.0)
    body = {"access_token": "novo", "refresh_token": "r2", "expire_in": ACCESS_TTL}
    token = auth._token_from(body, "r1", 67890)
    assert token.expires_in(1000.0) == 4 * 3600
    assert token.expiring(now=1000.0) is False
    assert token.expiring(now=1000.0 + 4 * 3600 - 10) is True


def test_token_store_grava_com_permissao_0600(tmp_path):
    store = TokenStore(tmp_path / "sub" / "t.json")
    store.save(Token("a", "r", 99.0, 1))
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    loaded = store.load()
    assert loaded is not None and loaded.access_token == "a" and loaded.shop_id == 1


def test_token_store_limpa(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    store.save(Token("a", "r", 99.0, 1))
    store.clear()
    assert store.load() is None


@respx.mock
def test_refresh_envia_assinatura_e_corpo(settings):
    route = respx.post(settings.host + TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "acesso-novo",
                "refresh_token": "refresh-novo",
                "expire_in": 14400,
                "shop_id": 67890,
            },
        )
    )
    auth = ShopeeAuth(settings, clock=lambda: 1_700_000_000.0)
    token = auth.refresh("refresh-velho", 67890)

    request = route.calls[0].request
    params = dict(request.url.params)
    expected_ts, expected_sign = make_sign(
        settings.partner_id, TOKEN_URL, settings.partner_key, timestamp=1_700_000_000
    )
    assert params["partner_id"] == "2001234"
    assert params["timestamp"] == str(expected_ts)
    assert params["sign"] == expected_sign
    assert "access_token" not in params

    payload = json.loads(request.content)
    assert payload == {
        "refresh_token": "refresh-velho",
        "partner_id": 2001234,
        "shop_id": 67890,
    }
    assert token.access_token == "acesso-novo"
    assert token.refresh_token == "refresh-novo"
    assert token.expires_at == 1_700_000_000.0 + 14400


@respx.mock
def test_refresh_erro_vira_auth_error(settings):
    respx.post(settings.host + TOKEN_URL).mock(
        return_value=httpx.Response(
            200, json={"error": "error_auth", "message": "refresh token expired"}
        )
    )
    with pytest.raises(AuthError) as exc:
        ShopeeAuth(settings).refresh("velho", 67890)
    assert exc.value.code == "error_auth"
    assert "refresh token expired" in str(exc.value)


@respx.mock
def test_refresh_sem_json_vira_auth_error(settings):
    respx.post(settings.host + TOKEN_URL).mock(return_value=httpx.Response(502, text="bad gateway"))
    with pytest.raises(AuthError) as exc:
        ShopeeAuth(settings).refresh("velho", 67890)
    assert exc.value.status_code == 502


def test_refresh_sem_shop_id(settings):
    sem_shop = Settings(partner_id=1, partner_key="k", shop_id=None)
    with pytest.raises(MissingToken):
        ShopeeAuth(sem_shop).refresh("r", None)


def test_refresh_sem_refresh_token(settings):
    with pytest.raises(MissingToken):
        ShopeeAuth(settings).refresh("", 67890)


@respx.mock
def test_token_manager_renova_quando_expira(settings):
    route = respx.post(settings.host + TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "novo", "refresh_token": "r2", "expire_in": 14400},
        )
    )
    store = TokenStore(settings.token_path)
    store.save(Token("velho", "r1", expires_at=0.0, shop_id=67890))
    manager = TokenManager(settings, store=store)

    access, token = manager.access_token()

    assert access == "novo"
    assert route.call_count == 1
    assert store.load().access_token == "novo"
    assert token.refresh_token == "r2"


@respx.mock
def test_token_manager_reaproveita_token_valido(settings, stored_token):
    route = respx.post(settings.host + TOKEN_URL)
    manager = TokenManager(settings)
    access, _ = manager.access_token()
    assert access == "access-abc"
    assert route.call_count == 0


@respx.mock
def test_token_manager_usa_env_quando_nao_ha_cache(settings):
    respx.post(settings.host + TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "novo", "refresh_token": "r2", "expire_in": 14400},
        )
    )
    manager = TokenManager(Settings(**{**settings.__dict__, "token_path": settings.token_path}))
    access, token = manager.access_token()
    assert access == "novo"
    assert token.shop_id == 67890


def test_token_manager_sem_nada_configurado():
    settings = Settings(partner_id=1, partner_key="k", shop_id=1, refresh_token="")
    with pytest.raises(MissingToken) as exc:
        TokenManager(settings).access_token()
    assert "SHOPEE_REFRESH_TOKEN" in str(exc.value)


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "2001234")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "k")
    monkeypatch.setenv("SHOPEE_SHOP_ID", "67890")
    monkeypatch.setenv("SHOPEE_SANDBOX", "1")
    monkeypatch.setenv("SHOPEE_WEBHOOK_PATH_SECRET", "s3")
    settings = Settings.from_env()
    assert settings.partner_id == 2001234
    assert settings.shop_id == 67890
    assert "test-stable" in settings.host
    assert settings.webhook_path_secret == "s3"


def test_settings_require_shop_lista_o_que_falta():
    with pytest.raises(ValueError) as exc:
        Settings(partner_id=1, partner_key="k").require_shop()
    assert "SHOPEE_SHOP_ID" in str(exc.value)
    assert "SHOPEE_REFRESH_TOKEN" in str(exc.value)
