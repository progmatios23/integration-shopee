from __future__ import annotations

import json

import httpx
import pytest
import respx

from shopee.auth import Token, TokenStore
from shopee.cli import main
from shopee.client import PRODUCT_UPDATE_PRICE, PRODUCT_UPDATE_STOCK
from shopee.config import Settings


@pytest.fixture
def ready(settings, sku_file):
    TokenStore(settings.token_path).save(
        Token("access-abc", "refresh-abc", expires_at=9_999_999_999.0, shop_id=67890)
    )
    return Settings(**{**settings.__dict__, "sku_map_path": str(sku_file)})


@respx.mock
def test_sync_atualiza_preco_e_estoque(ready, capsys):
    price = respx.post(ready.host + PRODUCT_UPDATE_PRICE).mock(
        return_value=httpx.Response(200, json={"error": ""})
    )
    stock = respx.post(ready.host + PRODUCT_UPDATE_STOCK).mock(
        return_value=httpx.Response(200, json={"error": ""})
    )

    code = main(
        ["sync", "--sku", "CAMISETA-PRETA-M", "--price", "89.9", "--stock", "7"],
        settings=ready,
    )

    assert code == 0
    assert price.call_count == 1
    assert stock.call_count == 1
    out = capsys.readouterr().out
    assert "updated" in out
    assert "CAMISETA-PRETA-M" in out


@respx.mock
def test_sync_dry_run_nao_chama_api(ready, capsys):
    price = respx.post(ready.host + PRODUCT_UPDATE_PRICE)
    code = main(["sync", "--sku", "CAMISETA-PRETA-M", "--price", "10", "--dry-run"], settings=ready)
    assert code == 0
    assert price.call_count == 0
    assert "skipped" in capsys.readouterr().out


@respx.mock
def test_sync_usa_model_id_do_mapa(ready):
    route = respx.post(ready.host + PRODUCT_UPDATE_STOCK).mock(
        return_value=httpx.Response(200, json={"error": ""})
    )
    main(["sync", "--sku", "CANECA-300ML", "--stock", "3"], settings=ready)
    payload = json.loads(route.calls[0].request.content)
    assert payload["stock_list"][0]["model_id"] == 9820000001


@respx.mock
def test_sync_sku_inexistente_falha(ready, capsys):
    code = main(["sync", "--sku", "FANTASMA", "--stock", "1"], settings=ready)
    assert code == 1
    assert "FANTASMA" in capsys.readouterr().err


@respx.mock
def test_sync_json(ready, capsys):
    respx.post(ready.host + PRODUCT_UPDATE_PRICE).mock(
        return_value=httpx.Response(200, json={"error": ""})
    )
    main(["sync", "--sku", "CAMISETA-PRETA-M", "--price", "50", "--json"], settings=ready)
    payload = json.loads(capsys.readouterr().out)
    assert payload == [
        {
            "sku": "CAMISETA-PRETA-M",
            "item_id": 2710000001,
            "model_id": 0,
            "price": 50.0,
            "stock": None,
            "dry_run": False,
            "status": "updated",
        }
    ]


@respx.mock
def test_token_mostra_expiracao(ready, capsys):
    code = main(["token"], settings=ready)
    assert code == 0
    out = capsys.readouterr().out
    assert "shop_id=67890" in out
    assert "expira_em=" in out


@respx.mock
def test_erro_de_configuracao_sai_com_codigo_1(capsys):
    settings = Settings(partner_id=None, partner_key="")
    code = main(["items"], settings=settings)
    assert code == 1
    assert "SHOPEE_PARTNER_ID" in capsys.readouterr().err
