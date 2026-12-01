from __future__ import annotations

import json

import httpx
import pytest
import respx

from shopee.auth import Token, TokenManager, TokenStore
from shopee.client import (
    ORDER_DETAIL,
    PRODUCT_BASE_INFO,
    PRODUCT_LIST,
    PRODUCT_UPDATE_PRICE,
    PRODUCT_UPDATE_STOCK,
    ShopeeClient,
)
from shopee.errors import SKUNotFound, ShopeeError
from shopee.sign import make_sign
from shopee.skus import ItemRef, SKUMap


def make_client(settings, http, sleep=None):
    store = TokenStore(settings.token_path)
    store.save(Token("access-abc", "refresh-abc", expires_at=9_999_999_999.0, shop_id=67890))
    return ShopeeClient(
        settings,
        tokens=TokenManager(settings, store=store, http=http),
        http=http,
        sleep=sleep or (lambda _s: None),
    )


def signed_path(client, path, request) -> None:
    params = dict(request.url.params)
    assert params["partner_id"] == "2001234"
    assert params["access_token"] == "access-abc"
    assert params["shop_id"] == "67890"
    expected_ts = int(params["timestamp"])
    _, expected_sign = make_sign(
        2001234, path, "testsecret",
        timestamp=expected_ts, access_token="access-abc", shop_id=67890,
    )
    assert params["sign"] == expected_sign


@respx.mock
def test_update_price(settings, http):
    route = respx.post(settings.host + PRODUCT_UPDATE_PRICE).mock(
        return_value=httpx.Response(200, json={"error": "", "response": {"price": 89.9}})
    )
    client = make_client(settings, http)

    result = client.update_price(2710000001, 89.9)

    assert result["response"]["price"] == 89.9
    request = route.calls[0].request
    signed_path(client, PRODUCT_UPDATE_PRICE, request)
    assert json.loads(request.content) == {
        "item_id": 2710000001,
        "price_list": [{"model_id": 0, "price": 89.9}],
    }


@respx.mock
def test_update_price_com_modelo_e_preco_original(settings, http):
    route = respx.post(settings.host + PRODUCT_UPDATE_PRICE).mock(
        return_value=httpx.Response(200, json={"error": ""})
    )
    client = make_client(settings, http)
    client.update_price(2710000002, 79.0, model_id=9820000001, original_price=99.0)
    body = json.loads(route.calls[0].request.content)
    assert body["price_list"] == [
        {"model_id": 9820000001, "price": 79.0, "original_price": 99.0}
    ]


@respx.mock
def test_update_stock(settings, http):
    route = respx.post(settings.host + PRODUCT_UPDATE_STOCK).mock(
        return_value=httpx.Response(200, json={"error": ""})
    )
    client = make_client(settings, http)
    client.update_stock(2710000001, 12)
    assert json.loads(route.calls[0].request.content) == {
        "item_id": 2710000001,
        "stock_list": [{"model_id": 0, "seller_stock": [{"stock": 12}]}],
    }


def test_update_stock_negativo(settings, http):
    client = make_client(settings, http)
    with pytest.raises(ValueError):
        client.update_stock(1, -1)


def test_update_price_zero(settings, http):
    client = make_client(settings, http)
    with pytest.raises(ValueError):
        client.update_price(1, 0)


@respx.mock
def test_erro_da_api_vira_shopee_error(settings, http):
    respx.post(settings.host + PRODUCT_UPDATE_PRICE).mock(
        return_value=httpx.Response(
            200,
            json={
                "error": "error_param",
                "message": "item_id is invalid",
                "request_id": "abc-123",
            },
        )
    )
    client = make_client(settings, http)
    with pytest.raises(ShopeeError) as exc:
        client.update_price(999, 10.0)
    assert exc.value.code == "error_param"
    assert exc.value.request_id == "abc-123"
    assert "item_id is invalid" in str(exc.value)


@respx.mock
def test_erro_http_sem_json(settings, http):
    respx.post(settings.host + PRODUCT_UPDATE_STOCK).mock(
        return_value=httpx.Response(500, text="<html>oops</html>")
    )
    client = make_client(settings, http)
    with pytest.raises(ShopeeError) as exc:
        client.update_stock(1, 1)
    assert exc.value.status_code == 500


@respx.mock
def test_rate_limit_repete_e_depois_acerta(settings, http):
    calls = []

    def responder(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, json={"error": "rate_limit", "message": "slow down"},
                                  headers={"Retry-After": "2"})
        return httpx.Response(200, json={"error": "", "response": {}})

    respx.post(settings.host + PRODUCT_UPDATE_STOCK).mock(side_effect=responder)
    sleeps = []
    client = make_client(settings, http, sleep=sleeps.append)

    client.update_stock(1, 3)

    assert len(calls) == 2
    assert sleeps == [2.0]


@respx.mock
def test_rate_limit_desiste_apos_max_retries(settings, http):
    route = respx.post(settings.host + PRODUCT_UPDATE_STOCK).mock(
        return_value=httpx.Response(429, json={"error": "rate_limit"})
    )
    client = make_client(settings, http, sleep=lambda _s: None)
    with pytest.raises(ShopeeError) as exc:
        client.update_stock(1, 3)
    assert exc.value.rate_limited is True
    assert route.call_count == client.max_retries + 1


@respx.mock
def test_iter_item_ids_pagina(settings, http):
    def responder(request):
        offset = int(dict(request.url.params)["offset"])
        if offset == 0:
            return httpx.Response(
                200,
                json={
                    "error": "",
                    "response": {
                        "item": [{"item_id": 1}, {"item_id": 2}],
                        "has_next_page": True,
                        "next_offset": 2,
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "error": "",
                "response": {"item": [{"item_id": 3}], "has_next_page": False},
            },
        )

    respx.get(settings.host + PRODUCT_LIST).mock(side_effect=responder)
    client = make_client(settings, http)
    assert list(client.iter_item_ids()) == [1, 2, 3]


@respx.mock
def test_iter_item_ids_respeita_teto(settings, http):
    respx.get(settings.host + PRODUCT_LIST).mock(
        return_value=httpx.Response(
            200,
            json={
                "error": "",
                "response": {
                    "item": [{"item_id": i} for i in range(10)],
                    "has_next_page": True,
                    "next_offset": 10,
                },
            },
        )
    )
    client = make_client(settings, http)
    assert len(list(client.iter_item_ids(max_items=15))) == 15


@respx.mock
def test_order_detail(settings, http):
    route = respx.get(settings.host + ORDER_DETAIL).mock(
        return_value=httpx.Response(
            200,
            json={
                "error": "",
                "response": {"order_list": [{"order_sn": "231231ABCDEF", "order_status": "READY_TO_SHIP"}]},
            },
        )
    )
    client = make_client(settings, http)
    order = client.order_detail("231231ABCDEF")
    assert order["order_status"] == "READY_TO_SHIP"
    params = dict(route.calls[0].request.url.params)
    assert params["order_sn_list"] == "231231ABCDEF"
    assert "order_status" in params["response_optional_fields"]


@respx.mock
def test_order_detail_inexistente(settings, http):
    respx.get(settings.host + ORDER_DETAIL).mock(
        return_value=httpx.Response(200, json={"error": "", "response": {"order_list": []}})
    )
    client = make_client(settings, http)
    with pytest.raises(ShopeeError):
        client.order_detail("000")


@respx.mock
def test_item_base_info(settings, http):
    route = respx.get(settings.host + PRODUCT_BASE_INFO).mock(
        return_value=httpx.Response(
            200, json={"error": "", "response": {"item_list": [{"item_id": 1}]}}
        )
    )
    client = make_client(settings, http)
    assert client.item_base_info([1]) == [{"item_id": 1}]
    assert dict(route.calls[0].request.url.params)["item_id_list"] == "1"


def test_item_base_info_vazio_nao_chama_api(settings, http):
    client = make_client(settings, http)
    with respx.mock(assert_all_called=False):
        assert client.item_base_info([]) == []


@respx.mock
def test_falha_de_limite_com_retry_after_invalido(settings, http):
    respx.post(settings.host + PRODUCT_UPDATE_STOCK).mock(
        side_effect=[
            httpx.Response(429, json={"error": "rate_limit"}, headers={"Retry-After": "abc"}),
            httpx.Response(500, text="erro"),
        ]
    )
    client = make_client(settings, http, sleep=lambda _s: None)
    with pytest.raises(ShopeeError):
        client.update_stock(1, 1)


def test_sku_map_encontra(tmp_path):
    path = tmp_path / "skus.json"
    path.write_text(
        json.dumps({"CAMISETA-PRETA-M": {"item_id": 2710000001, "model_id": 0}}),
        encoding="utf-8",
    )
    ref = SKUMap(path).get(" CAMISETA-PRETA-M ")
    assert ref == ItemRef("CAMISETA-PRETA-M", 2710000001, 0)


def test_sku_map_nao_encontrado(tmp_path):
    path = tmp_path / "skus.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SKUNotFound) as exc:
        SKUMap(path).get("NAO-EXISTE")
    assert "NAO-EXISTE" in str(exc.value)


def test_sku_map_add_persiste(tmp_path):
    path = tmp_path / "skus.json"
    path.write_text("{}", encoding="utf-8")
    store = SKUMap(path)
    store.add(ItemRef("NOVO", 42, 7))
    assert json.loads(path.read_text())["NOVO"] == {"item_id": 42, "model_id": 7}
    assert SKUMap(path).get("NOVO").model_id == 7
