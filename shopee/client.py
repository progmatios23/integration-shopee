"""Cliente da API v2: itens, preco, estoque e pedidos.

Toda requisicao e assinada com o access_token atual da loja. Quando a Shopee
responde erro de limite, o cliente espera e repete (backoff exponencial, no
maximo `max_retries`); qualquer outro erro sobe como `ShopeeError`.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Iterable, Mapping

import httpx

from .auth import TokenManager
from .config import Settings
from .errors import ShopeeError
from .sign import make_sign

PRODUCT_LIST = "/api/v2/product/get_item_list"
PRODUCT_BASE_INFO = "/api/v2/product/get_item_base_info"
PRODUCT_UPDATE_PRICE = "/api/v2/product/update_price"
PRODUCT_UPDATE_STOCK = "/api/v2/product/update_stock"
ORDER_DETAIL = "/api/v2/order/get_order_detail"


def _retry_delay(header: str | None, attempt: int) -> float:
    if header:
        try:
            return min(max(float(header), 0.0), 30.0)
        except ValueError:
            pass
    return float(min(2**attempt, 8))


class ShopeeClient:
    def __init__(
        self,
        settings: Settings,
        tokens: TokenManager | None = None,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ):
        settings.require_partner()
        self.settings = settings
        self.http = http or httpx.Client(timeout=settings.timeout)
        self.tokens = tokens or TokenManager(settings, http=self.http)
        self.sleep = sleep
        self.max_retries = max_retries

    # -- infraestrutura ---------------------------------------------------
    def _params(
        self, path: str, access_token: str, shop_id: int, timestamp: int | None = None
    ) -> dict[str, Any]:
        ts, sign = make_sign(
            self.settings.partner_id,  # type: ignore[arg-type]
            path,
            self.settings.partner_key,
            timestamp=timestamp,
            access_token=access_token,
            shop_id=shop_id,
        )
        return {
            "partner_id": self.settings.partner_id,
            "timestamp": ts,
            "access_token": access_token,
            "shop_id": shop_id,
            "sign": sign,
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: dict | None = None,
    ) -> dict:
        access_token, token = self.tokens.access_token()
        shop_id = token.shop_id or self.settings.shop_id
        if not shop_id:
            raise ShopeeError("shop_id ausente no token e no ambiente")
        query = self._params(path, access_token, int(shop_id))
        query.update({k: v for k, v in (params or {}).items() if v is not None})

        last: ShopeeError | None = None
        for attempt in range(self.max_retries + 1):
            response = self.http.request(
                method, self.settings.host + path, params=query, json=json
            )
            try:
                body = response.json()
            except ValueError:
                raise ShopeeError(
                    f"{path}: resposta nao e JSON (HTTP {response.status_code})",
                    status_code=response.status_code,
                ) from None
            if response.status_code < 400 and not body.get("error"):
                return body
            error = ShopeeError(
                f"{path}: {body.get('error') or 'HTTP ' + str(response.status_code)} "
                f"{body.get('message', '')}".strip(),
                code=str(body.get("error", "")),
                request_id=str(body.get("request_id", "")),
                status_code=response.status_code,
                payload=body,
            )
            if not error.rate_limited or attempt == self.max_retries:
                raise error
            last = error
            delay = _retry_delay(response.headers.get("Retry-After"), attempt)
            self.sleep(delay)
        raise last  # pragma: no cover - laco sempre retorna ou levanta

    # -- leitura ----------------------------------------------------------
    def iter_item_ids(
        self, status: str = "NORMAL", page_size: int = 50, max_items: int = 500
    ) -> Iterable[int]:
        offset = 0
        seen = 0
        while True:
            body = self.request(
                "GET",
                PRODUCT_LIST,
                params={
                    "offset": offset,
                    "page_size": page_size,
                    "item_status": status,
                },
            )
            response = body.get("response") or {}
            items = response.get("item") or []
            for item in items:
                yield int(item["item_id"])
                seen += 1
                if seen >= max_items:
                    return
            if not response.get("has_next_page"):
                return
            offset = int(response.get("next_offset", offset + page_size))

    def item_base_info(self, item_ids: Iterable[int]) -> list[dict]:
        ids = ",".join(str(int(i)) for i in item_ids)
        if not ids:
            return []
        body = self.request("GET", PRODUCT_BASE_INFO, params={"item_id_list": ids})
        return (body.get("response") or {}).get("item_list") or []

    def order_detail(
        self, order_sn: str, fields: str = "order_status,buyer_username,item_list"
    ) -> dict:
        body = self.request(
            "GET",
            ORDER_DETAIL,
            params={"order_sn_list": order_sn, "response_optional_fields": fields},
        )
        orders = (body.get("response") or {}).get("order_list") or []
        if not orders:
            raise ShopeeError(f"pedido nao encontrado: {order_sn}")
        return orders[0]

    # -- escrita ----------------------------------------------------------
    def update_price(
        self, item_id: int, price: float, model_id: int = 0, original_price: float | None = None
    ) -> dict:
        if price <= 0:
            raise ValueError("price precisa ser maior que zero")
        entry: dict[str, Any] = {"model_id": int(model_id), "price": round(float(price), 2)}
        if original_price is not None:
            entry["original_price"] = round(float(original_price), 2)
        body = self.request(
            "POST",
            PRODUCT_UPDATE_PRICE,
            json={"item_id": int(item_id), "price_list": [entry]},
        )
        return body

    def update_stock(self, item_id: int, stock: int, model_id: int = 0) -> dict:
        if stock < 0:
            raise ValueError("stock nao pode ser negativo")
        body = self.request(
            "POST",
            PRODUCT_UPDATE_STOCK,
            json={
                "item_id": int(item_id),
                "stock_list": [
                    {
                        "model_id": int(model_id),
                        "seller_stock": [{"stock": int(stock)}],
                    }
                ],
            },
        )
        return body
