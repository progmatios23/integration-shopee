"""CLI: `python -m shopee.cli sync --sku ... --price ... --stock ...`."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .auth import TokenManager
from .client import ShopeeClient
from .config import Settings
from .skus import SKUMap


def build_client(settings: Settings) -> ShopeeClient:
    settings.require_shop()
    return ShopeeClient(settings)


def cmd_token(args: argparse.Namespace, settings: Settings) -> int:
    manager = TokenManager(settings)
    access_token, token = manager.access_token()
    remaining = int(token.expires_in())
    prefix = access_token[:6] + "..." if access_token else "(vazio)"
    print(f"shop_id={token.shop_id} token={prefix} expira_em={remaining}s")
    return 0


def cmd_sync(args: argparse.Namespace, settings: Settings) -> int:
    client = build_client(settings)
    skus = SKUMap(settings.sku_map_path)
    results = []

    for sku in args.sku:
        ref = skus.get(sku)
        result = {
            "sku": ref.sku,
            "item_id": ref.item_id,
            "model_id": ref.model_id,
            "price": args.price,
            "stock": args.stock,
            "dry_run": args.dry_run,
        }
        if args.dry_run:
            result["status"] = "skipped"
        else:
            if args.price is not None:
                client.update_price(
                    ref.item_id, args.price, model_id=ref.model_id,
                    original_price=args.original_price,
                )
            if args.stock is not None:
                client.update_stock(ref.item_id, args.stock, model_id=ref.model_id)
            result["status"] = "updated"
        results.append(result)

    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for row in results:
            changed = ", ".join(
                f"{k}={row[k]}" for k in ("price", "stock") if row[k] is not None
            ) or "nada"
            print(f"{row['status']:>8}  {row['sku']}  item={row['item_id']}  {changed}")
    return 0


def cmd_items(args: argparse.Namespace, settings: Settings) -> int:
    client = build_client(settings)
    ids = list(client.iter_item_ids(max_items=args.limit))
    for item in client.item_base_info(ids):
        print(
            f"{item.get('item_id')}  {item.get('item_status', '?'):<10}"
            f" R$ {item.get('price_info', [{}])[0].get('current_price', '?')}"
            f"  {item.get('item_name', '')[:60]}"
        )
    if not ids:
        print("nenhum item na loja")
    return 0


def cmd_webhook(args: argparse.Namespace, settings: Settings) -> int:
    import uvicorn

    if args.event_log:
        from .webhook import create_app, jsonl_handler

        app = create_app(settings, jsonl_handler(args.event_log))
    else:
        from .webhook import create_app

        app = create_app(settings)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shopee", description="Shopee Open Platform: token, preco/estoque e push"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_token = sub.add_parser("token", help="mostra o token atual, renovando se preciso")
    p_token.set_defaults(func=cmd_token)

    p_sync = sub.add_parser("sync", help="atualiza preco e/ou estoque por SKU")
    p_sync.add_argument("--sku", action="append", required=True, help="repita para varios")
    p_sync.add_argument("--price", type=float, default=None)
    p_sync.add_argument("--original-price", type=float, default=None)
    p_sync.add_argument("--stock", type=int, default=None)
    p_sync.add_argument("--dry-run", action="store_true", help="resolve o SKU sem enviar")
    p_sync.add_argument("--json", action="store_true", help="saida em JSON")
    p_sync.set_defaults(func=cmd_sync)

    p_items = sub.add_parser("items", help="lista itens ativos da loja")
    p_items.add_argument("--limit", type=int, default=50)
    p_items.set_defaults(func=cmd_items)

    p_hook = sub.add_parser("webhook", help="sobe o receptor FastAPI do push")
    p_hook.add_argument("--host", default="127.0.0.1")
    p_hook.add_argument("--port", type=int, default=8000)
    p_hook.add_argument("--event-log", default="shopee-events.jsonl")
    p_hook.set_defaults(func=cmd_webhook)

    return parser


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = settings or Settings.from_env()
    try:
        return int(args.func(args, settings) or 0)
    except Exception as exc:  # erro de configuracao/API vai para stderr, sem stacktrace
        print(f"erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
