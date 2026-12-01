from __future__ import annotations

import base64
import hashlib
import hmac

import pytest

from shopee.errors import AuthError
from shopee.sign import (
    base_string,
    canonical_callback_url,
    make_sign,
    push_signature,
    verify_push,
)

BODY = (
    b'{"code":3,"shop_id":67890,"timestamp":1700000000,'
    b'"data":{"ordersn":"231231ABCDEF","status":"READY_TO_SHIP"}}'
)
CALLBACK = "https://loja.example.com/shopee/webhook"


def test_base_string_ordem_oficial():
    assert (
        base_string(2001234, "/api/v2/product/get_item_list", 1700000000, "ABCDEF", 67890)
        == "2001234/api/v2/product/get_item_list1700000000ABCDEF67890"
    )


def test_base_string_sem_token_para_auth():
    assert base_string(2001234, "/api/v2/auth/access_token/get", 1700000000) == (
        "2001234/api/v2/auth/access_token/get1700000000"
    )


def test_sign_vetor_conhecido():
    """Vetor conferido com `openssl dgst -sha256 -hmac testsecret`."""
    ts, sign = make_sign(
        2001234,
        "/api/v2/product/get_item_list",
        "testsecret",
        timestamp=1700000000,
        access_token="ABCDEF",
        shop_id=67890,
    )
    assert ts == 1700000000
    assert sign == "78abb97408981bd0681f9e6bbe8847bb2df711eebb20cb2176b1da285488ea15"


def test_sign_muda_com_shop_id_e_token():
    a = make_sign(1, "/api/v2/product/update_price", "k", timestamp=10, shop_id=1)[1]
    b = make_sign(1, "/api/v2/product/update_price", "k", timestamp=10, shop_id=2)[1]
    c = make_sign(1, "/api/v2/product/update_price", "k", timestamp=10, shop_id=1,
                  access_token="x")[1]
    assert len({a, b, c}) == 3


def test_sign_rejeita_path_com_query():
    with pytest.raises(ValueError):
        make_sign(1, "/api/v2/product/get_item_list?offset=0", "k")


def test_sign_rejeita_path_sem_barra():
    with pytest.raises(ValueError):
        make_sign(1, "api/v2/product/get_item_list", "k")


def test_sign_exige_partner_key():
    with pytest.raises(ValueError):
        make_sign(1, "/api/v2/product/get_item_list", "")


def test_push_signature_vetor_conhecido():
    assert push_signature(CALLBACK, BODY, "testsecret") == "vVEbPRpoSsL8uGpDLYVBhBZPrpIKGylBO3dtb6M86P4="


def test_push_signature_em_base64_do_hmac():
    digest = hmac.new(b"testsecret", CALLBACK.encode() + b"|" + BODY, hashlib.sha256).digest()
    assert push_signature(CALLBACK, BODY, "testsecret") == base64.b64encode(digest).decode()


def test_verify_push_aceita_assinatura_correta():
    sign = push_signature(CALLBACK, BODY, "testsecret")
    assert verify_push(CALLBACK, BODY, "testsecret", sign) is True
    assert verify_push(CALLBACK, BODY, "testsecret", f"  {sign} ") is True


def test_verify_push_recusa_corpo_alterado():
    sign = push_signature(CALLBACK, BODY, "testsecret")
    tampered = BODY.replace(b"READY_TO_SHIP", b"CANCELLED")
    assert verify_push(CALLBACK, tampered, "testsecret", sign) is False


def test_verify_push_recusa_url_diferente():
    sign = push_signature(CALLBACK, BODY, "testsecret")
    assert verify_push("https://outro.example.com/hook", BODY, "testsecret", sign) is False


def test_verify_push_recusa_chave_errada():
    sign = push_signature(CALLBACK, BODY, "testsecret")
    assert verify_push(CALLBACK, BODY, "outra-chave", sign) is False


@pytest.mark.parametrize("header", ["", " ", "nao-e-base64"])
def test_verify_push_recusa_header_vazio_ou_lixo(header):
    assert verify_push(CALLBACK, BODY, "testsecret", header) is False


def test_verify_push_sem_partner_key():
    assert verify_push(CALLBACK, BODY, "", push_signature(CALLBACK, BODY, "testsecret")) is False


def test_canonical_url_usa_configuracao_quando_existe():
    assert canonical_callback_url(CALLBACK + "/", raw_path="http://proxy/x") == CALLBACK


def test_canonical_url_reconstroi_do_proxy():
    url = canonical_callback_url("", "https://loja.example.com/shopee/webhook?x=1")
    assert url == "https://loja.example.com/shopee/webhook?x=1"


def test_auth_error_carrega_contexto():
    err = AuthError("falhou", code="error_auth", status_code=401)
    assert err.code == "error_auth"
    assert "error_auth" in str(err)
