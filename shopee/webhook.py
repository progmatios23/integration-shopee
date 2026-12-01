"""Webhook (push) de pedidos da Shopee.

Fluxo:
1. a Shopee envia POST com o corpo JSON e o header `Authorization` contendo
   HMAC-SHA256 base64 de `url|corpo_bruto`;
2. a assinatura e conferida sobre o corpo bruto, antes de qualquer parse;
3. responde 200 imediatamente (a Shopee reenvia se nao receber 2xx em ~5 s);
4. o processamento roda em background, com deduplicacao por
   `(code, shop_id, ordersn, timestamp)` para aguentar reenvio.

O handler padrao apenas registra o evento em JSONL. Para gravar no ERP, passe
`on_order=minha_funcao` em `create_app`.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse

from .config import Settings
from .sign import verify_push

log = logging.getLogger("shopee.webhook")

OrderHandler = Callable[[dict], None]


class Dedupe:
    """Cache em memoria com teto. Em multi-instancia, troque por Redis."""

    def __init__(self, maxlen: int = 4096, ttl: float = 24 * 3600):
        self.maxlen = maxlen
        self.ttl = ttl
        self._seen: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()

    def first_time(self, key: str, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        with self._lock:
            self._purge(current)
            if key in self._seen:
                return False
            self._seen[key] = current
            while len(self._seen) > self.maxlen:
                self._seen.popitem(last=False)
            return True

    def _purge(self, now: float) -> None:
        expired = [k for k, ts in self._seen.items() if now - ts > self.ttl]
        for key in expired:
            self._seen.pop(key, None)


def jsonl_handler(path: str | Path) -> OrderHandler:
    target = Path(path)

    def handle(event: dict) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    return handle


def create_app(
    settings: Settings | None = None,
    on_order: OrderHandler | None = None,
    *,
    dedupe: Dedupe | None = None,
    event_log: str | Path = "shopee-events.jsonl",
) -> FastAPI:
    settings = settings or Settings.from_env()
    handler = on_order or jsonl_handler(event_log)
    seen = dedupe or Dedupe()

    app = FastAPI(title="Shopee push receiver", version="0.1.0")

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "callback_url": settings.callback_url or None}

    @app.post("/shopee/webhook")
    async def webhook(request: Request, background: BackgroundTasks) -> JSONResponse:
        if settings.webhook_path_secret:
            if request.query_params.get("secret") != settings.webhook_path_secret:
                return JSONResponse({"error": "invalid path secret"}, status_code=403)

        raw = await request.body()
        signature = request.headers.get("authorization", "")
        callback = settings.callback_url or str(request.url)

        if not verify_push(callback, raw, settings.partner_key, signature):
            log.warning("push rejeitado: assinatura invalida url=%s", callback)
            return JSONResponse({"error": "invalid signature"}, status_code=401)

        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            return JSONResponse({"error": "body nao e JSON"}, status_code=400)

        code = int(body.get("code", 0) or 0)
        shop_id = int(body.get("shop_id", 0) or 0)
        data = body.get("data") or {}
        key = f"{code}:{shop_id}:{data.get('ordersn', '')}:{body.get('timestamp', '')}"

        if seen.first_time(key):
            background.add_task(_process, handler, body)
        return JSONResponse({"code": 0})

    return app


def _process(handler: OrderHandler, body: dict) -> None:
    try:
        handler(body)
    except Exception:  # pragma: no cover - handler de terceiro
        log.exception("falha ao processar push code=%s", body.get("code"))


def default_app() -> FastAPI:  # pragma: no cover - entrada do uvicorn
    return create_app(Settings.from_env())
