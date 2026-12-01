# integration-shopee

[![CI](https://github.com/progmatios23/integration-shopee/actions/workflows/ci.yml/badge.svg)](https://github.com/progmatios23/integration-shopee/actions/workflows/ci.yml)

Assinatura das chamadas, refresh de access token, atualização de preço e estoque
por SKU e receptor de push (webhook) de pedido da Shopee Open Platform, API v2.
Roda como CLI e como serviço FastAPI. 73 testes com `respx` e `TestClient`; a
suíte inteira passa sem partner ID, sem token e sem rede.

## Problema

Quem vende na Shopee e mantém estoque em planilha, ERP ou banco próprio abre o
Seller Centre e edita anúncio por anúncio. A API v2 resolve isso, mas cobra três
detalhes que quebram a primeira integração:

1. toda chamada precisa de `partner_id`, `timestamp`, `access_token`, `shop_id` e
   `sign`, nessa ordem exata dentro do HMAC;
2. o `access_token` vence em 4 horas e o `refresh_token` em 30 dias; sem guardar
   e renovar, o sync das 9h falha com `error_auth`;
3. o push de pedido só é aceito se o HMAC-SHA256 for calculado sobre a URL
   cadastrada mais o corpo bruto, antes de qualquer parse.

Este repositório implementa essas três partes e o caminho de escrita de preço e
estoque.

## Como funciona

```
console da Shopee                código do app
  partner_id  ─┐                       │
  partner_key ─┴──► shopee/sign.py ◄───┘
                        │  hmac_sha256(partner_key, partner_id+path+ts+token+shop_id)
                        ▼
ERP / planilha ──► shopee.cli sync --sku --price --stock ──► ShopeeClient ──► API v2
                                                                  ▲
Shopee ──► POST /shopee/webhook ──► verify_push (url|corpo bruto) ─┘
           (code=3, ordersn)        responde 200 e processa em background
```

- **`shopee/sign.py`** — base string na ordem oficial, HMAC-SHA256 em hex para as
  chamadas e em base64 para o push. `verify_push` compara em tempo constante e
  recusa corpo alterado, URL diferente ou chave errada.
- **`shopee/auth.py`** — refresh de token, cache em JSON com permissão `0600`,
  renovação quando faltam menos de 5 minutos (evita perder sync longo).
- **`shopee/client.py`** — `get_item_list` paginado, `get_item_base_info`,
  `update_price`, `update_stock` e `get_order_detail`. Retry com backoff quando a
  resposta é `rate_limit` ou HTTP 429, respeitando `Retry-After`.
- **`shopee/webhook.py`** — FastAPI: valida assinatura sobre o corpo bruto,
  responde `{"code": 0}` em seguida e processa em background, com deduplicação
  por `(code, shop_id, ordersn, timestamp)` para aguentar reenvio.
- **`shopee/skus.py`** — mapa `sku → {item_id, model_id}` em `skus.json`, para não
  gastar uma chamada de `get_item_list` por SKU.
- **`shopee/cli.py`** — `token`, `sync`, `items`, `webhook`.

## Requisitos de parceiro

Nada disso funciona sem uma conta de desenvolvedor aprovada em
<https://open.shopee.com>:

1. app criado no console, com `partner_id` e `partner_key`;
2. loja autorizada pelo fluxo OAuth da Shopee; o retorno traz `code` e `shop_id`,
   que o backend troca por `access_token` + `refresh_token`
   (`POST /api/v2/auth/access_token/get`);
3. URL de push cadastrada e aprovada no console — ela entra na assinatura, então
   `SHOPEE_CALLBACK_URL` precisa ser idêntica, incluindo query string;
4. permissões de produto (leitura/escrita) e de pedido no app da loja.

O refresh token expira em 30 dias. Este projeto não automatiza o fluxo de
autorização inicial: gere o primeiro `refresh_token` pelo console ou pelo fluxo
OAuth da sua aplicação e coloque em `SHOPEE_REFRESH_TOKEN`.

## Configurar

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # preencha com os dados do seu app
set -a && . ./.env && set +a
```

| Variável | Uso |
| :--- | :--- |
| `SHOPEE_PARTNER_ID` | ID do app no console |
| `SHOPEE_PARTNER_KEY` | chave usada no HMAC; nunca versionar |
| `SHOPEE_SHOP_ID` | loja que recebe as alterações |
| `SHOPEE_REFRESH_TOKEN` | primeiro token, vindo da autorização da loja |
| `SHOPEE_SANDBOX=1` | aponta para `partner.test-stable.shopeemobile.com` |
| `SHOPEE_CALLBACK_URL` | URL exata do push cadastrada no console |
| `SHOPEE_WEBHOOK_PATH_SECRET` | opcional: exige `?secret=...` no POST |
| `SHOPEE_SKU_MAP_PATH` | caminho do `skus.json` (padrão: `skus.json`) |
| `SHOPEE_TOKEN_PATH` | cache do token (padrão: `.shopee-tokens.json`) |

## Usar

```bash
# renova se preciso e mostra quanto falta para vencer
python -m shopee.cli token

# resolve o SKU no skus.json e envia preço e estoque
python -m shopee.cli sync --sku CAMISETA-PRETA-M --price 89.90 --stock 7

# vários SKUs, saída em JSON para log do cron
python -m shopee.cli sync --sku A --stock 3 --sku B --price 59.9 --json

# ensaio: resolve o SKU, imprime o que faria, não chama a API
python -m shopee.cli sync --sku CAMISETA-PRETA-M --price 10 --dry-run

# lista itens ativos
python -m shopee.cli items --limit 20

# sobe o receptor do push
python -m shopee.cli webhook --host 0.0.0.0 --port 8000 --event-log eventos.jsonl
```

`skus.json` (fora do Git, gerado a partir do seu catálogo):

```json
{
  "CAMISETA-PRETA-M": {"item_id": 2710000001, "model_id": 0},
  "CANECA-300ML": {"item_id": 2710000002, "model_id": 9820000001}
}
```

Receptor em produção: exponha `/shopee/webhook` por HTTPS (a URL precisa ser a
mesma cadastrada) e aponte o handler para o seu ERP:

```python
from shopee.config import Settings
from shopee.webhook import create_app

def grava_no_erp(evento: dict) -> None:
    ...

app = create_app(Settings.from_env(), grava_no_erp)
```

Sem `on_order`, o handler padrão grava uma linha JSON por evento em
`shopee-events.jsonl`.

## Rate limits

A Shopee aplica limite por app e por endpoint (as cotas mudam por categoria e
por janela; consulte o console do seu app). O cliente trata:

- HTTP 429 e `error` contendo `rate_limit`, `too_many` ou `frequency`;
- espera `Retry-After` quando presente (limitado a 30 s);
- sem header, backoff de 1, 2, 4 s; padrão de 3 tentativas, configurável em
  `ShopeeClient(max_retries=...)`.

O que ele não faz: enfileirar entre processos, respeitar cota diária ou dividir
lote grande em janelas. Para catálogo grande, rode em lotes e agende com folga.

## Testes

```bash
pytest -q      # 73 testes, sem token e sem rede
```

Cobrem: vetor de assinatura conferido com `openssl`, ordem da base string,
refresh (corpo e assinatura enviados), expiração em 4 h, cache `0600`, payload de
preço/estoque, paginação, erro de API, retry de rate limit, push com assinatura
válida/inválida/corpo alterado, duplicidade, path secret e os comandos da CLI.

## Limitações

- **Sem credencial real, a integração não funciona.** A suíte usa mock; o código
  não inventa resposta da Shopee. `pytest` passa, `sync` real exige partner ID,
  chave, shop ID e refresh token válidos.
- Endpoints cobertos: item, preço, estoque e detalhe de pedido. Não há criação de
  anúncio, mídia, cupom, frete, logística, devolução nem financeiro.
- `update_price`/`update_stock` usam `model_id` único por SKU. Anúncio com várias
  variações precisa de uma linha por variação no `skus.json`.
- Deduplicação do push é em memória: reinício do processo perde a janela. Com mais
  de uma instância, troque por Redis ou tabela com chave única.
- Push não é ordenado; eventos antigos podem chegar depois. O handler deve reler o
  pedido (`order_detail`) antes de gravar estado.
- Preço fora da faixa permitida pela loja é recusado pela Shopee; o erro sobe como
  `ShopeeError` com o `request_id` para abrir chamado.
- Sandbox não cobre todos os endpoints de produção; valide antes de apontar para a
  loja real.

## Estrutura

```
shopee/           assinatura, auth, cliente, skus, webhook, cli
tests/            73 testes (respx + TestClient)
.env.example      placeholders, nenhum segredo
.github/workflows CI com Python 3.11 e 3.12
```

Licença MIT.
