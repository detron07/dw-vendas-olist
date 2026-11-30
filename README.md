# DW Vendas Olist — Esquema Estrela + ETL

Data Warehouse construído a partir do dataset público
[Brazilian E-Commerce (Olist)](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce):
as 9 tabelas OLTP originais viram um **Esquema Estrela** com 5 dimensões e 1 fato no PostgreSQL.

```
dim_tempo ─┐                ┌─ dim_produto
dim_cliente ┼── fato_vendas ─┼─ dim_vendedor
            │  (1 linha por  └─ dim_pagamento
            │  item de pedido)
dim_tempo ──┘  (role-playing: data de compra e data de entrega)
```

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `sql/01_ddl.sql` | Criação das tabelas (dimensões → fato), PKs, FKs, índices e registros sentinela `-1` |
| `etl/extract.py` | Leitura dos 9 CSVs |
| `etl/transform.py` | Limpeza, colunas derivadas, chaves substitutas e as 3 pegadinhas da Olist |
| `etl/load.py` | Recria o esquema e carrega tudo via `COPY` numa única transação |
| `etl/validate.py` | Confere a carga contra os CSVs (contagens, somas, integridade) |
| `sql/02_consultas_olap.sql` | 8 consultas analíticas (ROLLUP, window functions, FILTER) |
| `dashboard/app.py` | Dashboard Streamlit conectado ao DW |
| `docs/relatorio_etl.md` | Números da limpeza, gerados automaticamente a cada execução do ETL |

## Pré-requisitos no Windows

**Antes de executar qualquer etapa do projeto, instale o WSL 2 e o Docker Desktop.**

### 1. Instale o WSL 2

Abra o **PowerShell como administrador** e execute:

```powershell
wsl --install
```

Reinicie o computador se o Windows solicitar. Se o WSL já estiver instalado, execute `wsl --update` e confira o estado com `wsl --status`.

### 2. Instale o Docker Desktop

No PowerShell, execute:

```powershell
winget install --id Docker.DockerDesktop --exact
```

Se o `winget` estiver indisponível, use o [instalador do Docker Desktop para Windows](https://www.docker.com/products/docker-desktop/).

### 3. Abra o Docker Desktop e confira a conexão

Abra o **Docker Desktop** pelo menu Iniciar, conclua a configuração inicial e confirme que a opção **Use the WSL 2 based engine** está habilitada nas configurações. Aguarde o motor do Docker iniciar e, no PowerShell, execute:

```powershell
docker info
```

A seção `Server` deve aparecer sem erro de conexão. **Mantenha o Docker Desktop em execução** enquanto estiver usando o projeto.

O Docker executa o PostgreSQL. O ETL e o dashboard são executados com Python no Windows. Rode os comandos abaixo na pasta que contém o arquivo `docker-compose.yml`.

## Como rodar

**1. Dataset.** Baixe e extraia o dataset público do Kaggle diretamente em `data/raw/` (os CSVs são ignorados pelo Git):

Linux / macOS / Git Bash:

```bash
curl -L -f -o data/raw/olist.zip https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce
tar -xf data/raw/olist.zip -C data/raw && rm data/raw/olist.zip
```

Windows (PowerShell):

```powershell
curl.exe -L -f -o data/raw/olist.zip https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce
tar.exe -xf data/raw/olist.zip -C data/raw; Remove-Item data/raw/olist.zip
```

**2. Ambiente Python.**

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**3. Banco.** Se a porta 5432 já estiver em uso na sua máquina, copie `.env.example` para `.env`
e troque `POSTGRES_PORT` para `5433`.

```bash
docker compose up -d
```

**4. ETL, validação e consultas.** Aguarde o contêiner `dw_olist_db` aparecer como `healthy` antes de executar a carga.

```bash
python -m etl.main          # extrai, transforma e carrega (~10 s)
python -m etl.validate      # 24 checagens CSV x DW; sai com erro se alguma falhar
docker cp ./sql/02_consultas_olap.sql dw_olist_db:/tmp/02_consultas_olap.sql
docker compose exec postgres psql -U admin -d dw_olist -v ON_ERROR_STOP=1 -f /tmp/02_consultas_olap.sql
```

`python -m etl.main --sem-carga` roda só extração e transformação, sem precisar do banco.

**5. Dashboard.**

```bash
streamlit run dashboard/app.py
```

## Regras de transformação

| Problema na origem | Tratamento |
|---|---|
| **Pagamentos múltiplos** (2.961 pedidos, até 29 pagamentos) | Um pagamento principal por pedido: o de maior valor (empate → menor `payment_sequential`). Pedido sem pagamento → `sk_tipo_pagamento = -1` |
| **Avaliações duplicadas** (547 pedidos) | Mantém a avaliação mais recente (`review_answer_timestamp`) |
| **Pedidos sem data de entrega** (2.454 itens) | `sk_tempo_entrega = -1` (sentinela "Não Entregue") e `dias_para_entrega`/`dias_atraso` = `NULL`. A regra segue a data, não o status (há 8 pedidos "delivered" sem data) |
| Categoria nula (610 produtos) | `'Não Informado'` |
| Cidades sujas nos vendedores (`lages - sc`, `sbc/sp`, `04482255`, e-mail) | Remove sufixos de UF/barras; valores inválidos ou siglas são recuperados pelo CEP na tabela de geolocalização |
| Cliente com vários `customer_id` | Uma linha por `customer_unique_id`, com o endereço do pedido mais recente |

Sem os dois primeiros tratamentos, o JOIN de `order_items` com pagamentos e avaliações geraria
117.329 linhas em vez de 112.650 e inflaria o faturamento em R$ 647 mil.

Colunas derivadas: `regiao` (UF → região do IBGE), `valor_total_item` (preço + frete),
`dias_para_entrega` (entrega − compra) e `dias_atraso` (entrega − estimativa; > 0 = atrasado).
