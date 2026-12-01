"""Mapa SKU -> item da loja.

Formato (`skus.json`), versionavel fora do repositorio:

    {
      "CAMISETA-PRETA-M": {"item_id": 2710000000, "model_id": 0},
      "CANECA-300ML":     {"item_id": 2710000001, "model_id": 9820000001}
    }

`item_id` e o ID global da loja; `model_id` e 0 quando o anuncio nao tem
variacao. Manter o mapa em arquivo evita um `get_item_list` a cada sync.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .errors import SKUNotFound


@dataclass(frozen=True)
class ItemRef:
    sku: str
    item_id: int
    model_id: int = 0


class SKUMap:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._cache: dict[str, ItemRef] = {}

    def load(self) -> dict[str, ItemRef]:
        if not self.path.exists():
            return {}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("skus.json precisa ser um objeto {sku: {item_id, model_id}}")
        self._cache = {
            str(sku).strip(): ItemRef(
                sku=str(sku).strip(),
                item_id=int(value["item_id"]),
                model_id=int(value.get("model_id", 0) or 0),
            )
            for sku, value in raw.items()
        }
        return self._cache

    def get(self, sku: str) -> ItemRef:
        if not self._cache:
            self.load()
        key = sku.strip()
        if key not in self._cache:
            raise SKUNotFound(
                f"SKU {key!r} nao esta em {self.path}; adicione o item_id do anuncio"
            )
        return self._cache[key]

    def add(self, ref: ItemRef) -> None:
        if not self._cache:
            self.load()
        self._cache[ref.sku] = ref
        payload = {
            sku: {"item_id": item.item_id, "model_id": item.model_id}
            for sku, item in sorted(self._cache.items())
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
