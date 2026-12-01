from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from shopee.config import Settings
from shopee.sign import push_signature
from shopee.webhook import Dedupe, create_app, jsonl_handler

CALLBACK = "https://loja.example.com/shopee/webhook"


def body(order_sn: str = "231231ABCDEF", code: int = 3) -> bytes:
    return json.dumps(
        {
            "code": code,
            "shop_id": 67890,
            "timestamp": 1700000000,
            "data": {"ordersn": order_sn, "status": "READY_TO_SHIP"},
        }
    ).encode()


@pytest.fixture
def received():
    return []


@pytest.fixture
def client(settings, received, tmp_path):
    settings = Settings(**{**settings.__dict__, "callback_url": CALLBACK})
    app = create_app(settings, received.append, event_log=tmp_path / "events.jsonl")
    return TestClient(app)


def post(client, raw: bytes, signature: str | None = None, url: str = "/shopee/webhook"):
    headers = {}
    if signature is not None:
        headers["Authorization"] = signature
    return client.post(url, content=raw, headers=headers)


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["callback_url"] == CALLBACK


def test_push_valido_processa_em_background(client, received):
    raw = body()
    response = post(client, raw, push_signature(CALLBACK, raw, "testsecret"))
    assert response.status_code == 200
    assert response.json() == {"code": 0}
    assert len(received) == 1
    assert received[0]["data"]["ordersn"] == "231231ABCDEF"


def test_push_assinatura_invalida(client, received):
    raw = body()
    response = post(client, raw, push_signature(CALLBACK, raw, "outra-chave"))
    assert response.status_code == 401
    assert response.json() == {"error": "invalid signature"}
    assert received == []


def test_push_sem_header(client, received):
    response = post(client, body())
    assert response.status_code == 401
    assert received == []


def test_push_corpo_alterado_depois_da_assinatura(client, received):
    raw = body()
    signature = push_signature(CALLBACK, raw, "testsecret")
    tampered = raw.replace(b"READY_TO_SHIP", b"CANCELLED")
    assert post(client, tampered, signature).status_code == 401
    assert received == []


def test_push_json_invalido_com_assinatura_valida(client, received):
    raw = b"{nao-e-json"
    response = post(client, raw, push_signature(CALLBACK, raw, "testsecret"))
    assert response.status_code == 400
    assert received == []


def test_push_duplicado_processa_uma_vez(client, received):
    raw = body()
    signature = push_signature(CALLBACK, raw, "testsecret")
    assert post(client, raw, signature).status_code == 200
    assert post(client, raw, signature).status_code == 200
    assert len(received) == 1


def test_push_de_pedidos_diferentes_processa_os_dois(client, received):
    for order in ("A1", "A2"):
        raw = body(order_sn=order)
        post(client, raw, push_signature(CALLBACK, raw, "testsecret"))
    assert [item["data"]["ordersn"] for item in received] == ["A1", "A2"]


def test_path_secret_ausente_bloqueia(settings, received):
    secret = "s3"
    callback = f"{CALLBACK}?secret={secret}"
    settings = Settings(
        **{**settings.__dict__, "callback_url": callback, "webhook_path_secret": secret}
    )
    app = create_app(settings, received.append)
    client = TestClient(app)
    raw = body()
    signature = push_signature(callback, raw, "testsecret")

    assert post(client, raw, signature).status_code == 403
    assert post(client, raw, signature, url=f"/shopee/webhook?secret={secret}").status_code == 200
    assert len(received) == 1


def test_handler_que_falha_nao_derruba_a_resposta(client):
    def explode(_event):
        raise RuntimeError("erp fora do ar")

    settings = Settings(partner_id=1, partner_key="testsecret", callback_url=CALLBACK)
    app = create_app(settings, explode)
    client = TestClient(app, raise_server_exceptions=False)
    raw = body()
    response = post(client, raw, push_signature(CALLBACK, raw, "testsecret"))
    assert response.status_code == 200


def test_dedupe_expira_pela_idade():
    cache = Dedupe(maxlen=10, ttl=100)
    assert cache.first_time("k", now=1000) is True
    assert cache.first_time("k", now=1050) is False
    assert cache.first_time("k", now=1200) is True


def test_dedupe_respeita_teto():
    cache = Dedupe(maxlen=2, ttl=10_000)
    assert cache.first_time("a") is True
    assert cache.first_time("b") is True
    assert cache.first_time("c") is True
    assert cache.first_time("a") is True  # saiu do cache pelo teto


def test_jsonl_handler_grava_uma_linha(tmp_path):
    path = tmp_path / "eventos" / "log.jsonl"
    handler = jsonl_handler(path)
    handler({"code": 3, "data": {"ordersn": "X1"}})
    handler({"code": 3, "data": {"ordersn": "X2"}})
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[1])["data"]["ordersn"] == "X2"
