# RNP Hourly Marketing Mart Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an hourly Railway pipeline for three Wildberries cabinets that collects Order Feed, funnel, advertising, and official prices, reads external SERP PostgreSQL data, and publishes `mart.rnp_sku_hour` plus `mart.rnp_sku_day`.

**Architecture:** A small Python package uses `requests` for WB APIs and `psycopg` for PostgreSQL. Collectors return normalized records, repositories persist idempotent current/history/snapshot facts, SQL transformations create hourly deltas and as-of SERP/price data, and a transactional publisher replaces only affected mart hours. DataLens construction is not part of this repository.

**Tech Stack:** Python 3.13, requests 2.32, psycopg 3.2, PostgreSQL 15+, pytest 8, Railway Docker cron.

## Global Constraints

- The service runs hourly using `Asia/Yekaterinburg` reporting hours.
- Cabinets are `main`, `second`, and `third`; every seller-owned fact includes `owner_id`.
- `wb_serp` remains a separate service; RNP reads schemas `serp.batches`, `serp.products`, and `serp.query_totals` only.
- Order Feed is authoritative for orders and statuses; one `srid` is one item.
- Order revenue is `SUM(sellerPrice)` by `createdAt`, never average price multiplied by quantity.
- Negative hourly revisions and attribution differences are retained and flagged, never clamped to zero.
- Tokens exist only in environment variables and must not be logged or stored.
- DataLens dashboard construction is outside scope.
- Implementation is sequential in the root session; do not dispatch subagents.

---

## File Structure

```text
wb_rnp/
  pyproject.toml                  package metadata and test configuration
  requirements.txt               pinned Railway runtime dependencies
  Dockerfile                     Railway image
  railway.json                   hourly cron and no-restart job policy
  README.md                      configuration, commands, tables, operations
  src/wb_rnp/
    __init__.py
    config.py                    environment parsing and cabinet definitions
    timeutils.py                 UTC/local hour conversion and safe division
    http.py                      retrying JSON HTTP client without secret logging
    models.py                    normalized dataclasses shared by collectors/stores
    collectors.py               Order Feed, funnel, advertising, price API clients
    db.py                        psycopg connection and transaction helpers
    repository.py                raw upserts, snapshots, watermarks, run logging
    transforms.py                pure delta, organic, price, and SERP calculations
    mart.py                      affected-hour rebuild and reconciliation
    pipeline.py                  one-cabinet and all-cabinet orchestration
    cli.py                       migrate/run/check command entry point
    sql/001_initial.sql          schemas, raw/stage/mart/ops objects and indexes
  tests/
    fixtures/*.json              sanitized WB/SERP response examples
    test_config.py
    test_collectors.py
    test_repository.py
    test_transforms.py
    test_mart.py
    test_pipeline.py
```

---

### Task 1: Package, configuration, and time contracts

**Files:**
- Create: `pyproject.toml`
- Create: `requirements.txt`
- Create: `src/wb_rnp/__init__.py`
- Create: `src/wb_rnp/config.py`
- Create: `src/wb_rnp/timeutils.py`
- Create: `tests/test_config.py`

**Interfaces:**
- Produces: `CabinetConfig(owner_id, analytics_token, promotion_token, prices_token)`.
- Produces: `Settings(database_url, timezone, overlap_hours, cabinets)` and `Settings.from_env(env)`.
- Produces: `local_hour(datetime, ZoneInfo) -> datetime` and `safe_ratio(numerator, denominator) -> Decimal | None`.

- [ ] **Step 1: Write failing configuration and time tests**

```python
def test_settings_reads_three_cabinets_without_exposing_tokens(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.setenv("RNP_CABINETS", "main,second,third")
    for owner in ("MAIN", "SECOND", "THIRD"):
        monkeypatch.setenv(f"WB_ANALYTICS_TOKEN_{owner}", f"analytics-{owner}")
        monkeypatch.setenv(f"WB_PROMOTION_TOKEN_{owner}", f"promotion-{owner}")
        monkeypatch.setenv(f"WB_PRICES_TOKEN_{owner}", f"prices-{owner}")
    settings = Settings.from_env(os.environ)
    assert [item.owner_id for item in settings.cabinets] == ["main", "second", "third"]
    assert "analytics-MAIN" not in repr(settings)

def test_local_hour_uses_yekaterinburg():
    value = datetime(2026, 8, 10, 12, 45, tzinfo=timezone.utc)
    assert local_hour(value, ZoneInfo("Asia/Yekaterinburg")).isoformat() == "2026-08-10T17:00:00+05:00"
```

- [ ] **Step 2: Run tests and verify import failures**

Run: `python -m pytest tests/test_config.py -q`

Expected: FAIL because `wb_rnp.config` and `wb_rnp.timeutils` do not exist.

- [ ] **Step 3: Implement immutable settings and helpers**

Implement token fields with `repr=False`, validate all required tokens per enabled cabinet, default timezone to `Asia/Yekaterinburg`, and default watermark overlap to two hours. `safe_ratio` returns `None` for zero or missing denominators.

- [ ] **Step 4: Add packaging and pinned dependencies**

Use `src` layout with Python `>=3.13`. Runtime dependencies are `requests==2.32.4` and `psycopg[binary]==3.2.9`; development dependency is `pytest==8.4.1`.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_config.py -q`

Expected: PASS.

Commit: `git commit -am "feat: scaffold RNP configuration"` after adding the new files.

---

### Task 2: PostgreSQL schemas and repository primitives

**Files:**
- Create: `src/wb_rnp/sql/001_initial.sql`
- Create: `src/wb_rnp/db.py`
- Create: `src/wb_rnp/repository.py`
- Create: `tests/test_repository.py`

**Interfaces:**
- Produces: `connect(database_url) -> psycopg.Connection`.
- Produces: `apply_migrations(connection) -> None`.
- Produces: `Repository.begin_run`, `finish_run`, `get_watermark`, `set_watermark`.
- Produces raw persistence methods defined in later tasks without committing inside the methods.

- [ ] **Step 1: Write a schema contract test**

The test reads `001_initial.sql` and asserts creation of schemas `core`, `raw`, `stage`, `mart`, and `ops`; primary key text for `raw.order_feed_current (owner_id, srid)`; mart uniqueness for `(hour_start_local, owner_id, nm_id)`; and foreign-key-free reads from external `serp` tables.

- [ ] **Step 2: Run the repository test and verify failure**

Run: `python -m pytest tests/test_repository.py -q`

Expected: FAIL because SQL and repository files do not exist.

- [ ] **Step 3: Create the initial SQL migration**

Create all tables from the approved design. Snapshot tables use observation time in their primary keys. Monetary columns use `numeric(18,2)`, rates use `numeric(18,6)`, timestamps use `timestamptz`, and raw API fragments needed for audit use `jsonb`. Add indexes for `(owner_id, nm_id, business_date)`, `(owner_id, updated_at)`, and SERP batch/time lookups.

The mart includes exact order flows, status flows, cumulative and delta funnel/advertising fields, organic estimates, official/public price fields, SERP metrics, per-source observed timestamps, freshness flags, `revision_flag`, `attribution_mismatch_flag`, and `data_complete`.

- [ ] **Step 4: Implement migration and operations repositories**

`apply_migrations` splits the versioned file only at explicit `-- statement-breakpoint` markers and records version `001_initial` in `ops.schema_migrations`. Watermarks advance only inside the caller's successful transaction.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_repository.py -q`

Expected: PASS.

Commit: `git commit -am "feat: add RNP PostgreSQL schema"` after staging new files.

---

### Task 3: Normalized models and Order Feed collection

**Files:**
- Create: `src/wb_rnp/models.py`
- Create: `src/wb_rnp/http.py`
- Create: `src/wb_rnp/collectors.py`
- Create: `tests/fixtures/order_feed_page_1.json`
- Create: `tests/fixtures/order_feed_page_2.json`
- Create: `tests/test_collectors.py`

**Interfaces:**
- Produces: `OrderRecord(owner_id, srid, nm_id, chrt_id, created_at, updated_at, status, cancel_type, seller_price, warehouse_name, warehouse_region, is_mp, destination_city, destination_district, is_b2b)`.
- Produces: `OrderFeedCollector.fetch(owner, start, end) -> list[OrderRecord]`.
- Consumes: `JsonHttpClient.request_json(method, url, token, params=None, payload=None)`.

- [ ] **Step 1: Write fixed-snapshot pagination tests**

Mock two API responses. Assert the first payload contains `offset=0` and no `snapshotTime`; the second contains `offset=10000` and the first response's exact `snapshotTime`; both use identical period and filter values. Assert two normalized orders with timezone-aware timestamps and `Decimal` prices.

- [ ] **Step 2: Run the collector test and verify failure**

Run: `python -m pytest tests/test_collectors.py -q`

Expected: FAIL because collector classes are missing.

- [ ] **Step 3: Implement the safe HTTP client**

Retry 429 using `Retry-After` or 61 seconds, retry 5xx with bounded exponential backoff, apply a 120-second timeout, and raise typed errors containing endpoint/status but never headers or tokens.

- [ ] **Step 4: Implement Order Feed pagination and normalization**

Use endpoint `/api/analytics/v1/order-feed`, `limit=10000`, empty product filters, and continue until the response contains fewer than 10000 orders. Reject a later response whose `snapshotTime` differs from the first page.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_collectors.py -q`

Expected: PASS.

Commit: `git commit -am "feat: collect paginated order feed"` after staging fixtures and sources.

---

### Task 4: Funnel, advertising, and official-price collectors

**Files:**
- Modify: `src/wb_rnp/models.py`
- Modify: `src/wb_rnp/collectors.py`
- Create: `tests/fixtures/funnel_history.json`
- Create: `tests/fixtures/fullstats.json`
- Create: `tests/fixtures/official_prices.json`
- Modify: `tests/test_collectors.py`

**Interfaces:**
- Produces: `FunnelSnapshot` normalized by owner, `nm_id`, business date, and observation time.
- Produces: `AdSnapshot` normalized by owner, campaign, `nm_id`, business date, and observation time.
- Produces: `PriceSnapshot` normalized by owner, `nm_id`, size, and observation time.
- Produces: `FunnelCollector.fetch`, `AdvertisingCollector.fetch`, and `PriceCollector.fetch`.

- [ ] **Step 1: Add failing normalization tests**

Assert funnel fields `openCount`, `cartCount`, `orderCount`, and buyout values; advertising fields `views`, `clicks`, `atbs`, `orders`, `sum`, and `sum_price` at campaign/SKU/day grain; and official `price`, `discountedPrice`, `clubDiscountedPrice`, `discount`, and `clubDiscount` for every returned size.

- [ ] **Step 2: Run focused tests and verify failure**

Run: `python -m pytest tests/test_collectors.py -q`

- [ ] **Step 3: Implement collectors using existing repository patterns**

Adapt request/flattening behavior from the existing local `run_wb_sales_funnel_history.py`, `run_wb_adv_campaigns.py`, and `run_wb_prices_goods_filter.py`, but return dataclasses instead of CSV rows. Funnel batches contain at most 20 `nmId` values. Fullstats campaign batches contain at most 50 IDs. Price pagination uses limit 1000 until an empty `listGoods` response.

- [ ] **Step 4: Preserve source totals and observation metadata**

Every record includes `observed_at`, source business date, currency, and source identifiers needed for reconciliation. Do not calculate hourly deltas in collectors.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_collectors.py -q`

Expected: PASS.

Commit: `git commit -am "feat: collect funnel ads and prices"`.

---

### Task 5: Idempotent raw persistence and order status history

**Files:**
- Modify: `src/wb_rnp/repository.py`
- Modify: `tests/test_repository.py`

**Interfaces:**
- Produces: `upsert_orders(records, observed_at) -> set[date]`.
- Produces: `insert_funnel_snapshots(records)`, `insert_ad_snapshots(records)`, and `insert_price_snapshots(records)`.
- Produces: `list_product_ids(owner_id) -> list[int]` and `list_campaign_ids(owner_id) -> list[int]`.

- [ ] **Step 1: Write repository tests with a recording connection**

Assert Order Feed uses `INSERT ... ON CONFLICT (owner_id, srid) DO UPDATE`; repeated identical observations do not append duplicate status history; a changed status appends one history row; and the affected date set contains both creation and status dates.

- [ ] **Step 2: Verify the new tests fail**

Run: `python -m pytest tests/test_repository.py -q`

- [ ] **Step 3: Implement batched persistence**

Use `executemany` for normalized rows. Snapshot inserts use `ON CONFLICT DO NOTHING` on their immutable observation keys. Order current rows update only mutable status fields and `last_seen_at`. Status history uniqueness is `(owner_id, srid, status, updated_at)`.

- [ ] **Step 4: Add transaction-bound watermark behavior**

Repository methods never call `commit`. The pipeline writes raw rows, records affected hours, updates the watermark, and commits as one unit. Exceptions roll back all four.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_repository.py -q`

Expected: PASS.

Commit: `git commit -am "feat: persist RNP source history"`.

---

### Task 6: Hourly deltas, SERP reduction, price alignment, and KPI formulas

**Files:**
- Create: `src/wb_rnp/transforms.py`
- Create: `tests/test_transforms.py`

**Interfaces:**
- Produces: `snapshot_deltas(previous, current, metric_names) -> DeltaResult`.
- Produces: `reduce_serp_batch(rows) -> SerpSkuSnapshot`.
- Produces: `calculate_price_metrics(official, public, market_prices) -> PriceMetrics`.
- Produces: `calculate_kpis(inputs) -> KpiMetrics`.

- [ ] **Step 1: Write failing pure-function tests**

Cover: positive hourly deltas; negative revision retained with `revision_flag=True`; missing previous snapshot returns no fabricated delta; four SERP batches reduced independently without summing sales; minimum official size price aligned to minimum public price; market average/median gaps; SPP formulas; organic differences; zero-denominator CR/CTR/DRR returning `None`.

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_transforms.py -q`

- [ ] **Step 3: Implement decimal-safe transformations**

Use `Decimal` for money and rates. SERP per-batch fields include average/median/best/worst/latest position, TOP-N shares, advertised share, public price statistics, market statistics, and observed query count. `organic_*` values are not clamped.

- [ ] **Step 4: Implement as-of selection semantics**

Expose `latest_asof(observations, hour_end)` that returns only observations with `observed_at <= hour_end`, plus age in hours. It must never use a future SERP or price snapshot.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_transforms.py -q`

Expected: PASS.

Commit: `git commit -am "feat: calculate hourly RNP metrics"` after staging the new file.

---

### Task 7: Mart rebuild, daily view, and reconciliation

**Files:**
- Create: `src/wb_rnp/mart.py`
- Create: `tests/test_mart.py`
- Modify: `src/wb_rnp/sql/001_initial.sql`

**Interfaces:**
- Produces: `MartBuilder.rebuild_hours(connection, affected_hours) -> BuildResult`.
- Produces: `MartBuilder.reconcile(connection, affected_hours) -> list[QualityIssue]`.

- [ ] **Step 1: Write mart SQL contract tests**

Assert the rebuild query starts from a distinct `hour × owner × nm` spine, pre-aggregates every source before joining, selects latest as-of SERP/price values, and uses `ON CONFLICT` on the mart key. Assert no join exists directly from individual `serp.products` rows to order facts.

- [ ] **Step 2: Write daily aggregation tests**

Given two hourly rows, assert exact flows and calculated deltas sum, while cumulative funnel/ad values, public price, official price, SPP, and SERP positions use the last valid observation. Assert `data_complete` and freshness flags are preserved conservatively.

- [ ] **Step 3: Implement affected-hour rebuild**

Load affected hours into a temporary table, delete/rebuild only those mart keys, and publish in the same transaction. The product/hour spine is the union of exact order events, status events, available daily snapshots, and enabled `core.dim_product` rows for the current local day.

- [ ] **Step 4: Implement reconciliation and quality persistence**

Compare distinct `srid` and `sellerPrice` totals with mart results, latest fullstats totals with advertising cumulative values, and latest funnel totals with funnel cumulative values. Insert structured issues into `ops.data_quality`; hard uniqueness or financial reconciliation failures prevent publication, while stale optional SERP creates warnings.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_mart.py -q`

Expected: PASS.

Commit: `git commit -am "feat: publish hourly and daily RNP marts"`.

---

### Task 8: Pipeline orchestration and CLI

**Files:**
- Create: `src/wb_rnp/pipeline.py`
- Create: `src/wb_rnp/cli.py`
- Create: `tests/test_pipeline.py`

**Interfaces:**
- Produces: `Pipeline.run_owner(cabinet, now) -> OwnerRunResult`.
- Produces: `Pipeline.run_all(now=None) -> RunResult`.
- Produces commands: `python -m wb_rnp.cli migrate`, `run`, and `check`.

- [ ] **Step 1: Write a failing end-to-end fixture test**

Use fake collectors and a recording repository for all three cabinets. Assert each cabinet runs independently, a failed cabinet is recorded without preventing the remaining cabinets, successful watermarks advance, failed watermarks do not, and the mart receives the union of affected hours.

- [ ] **Step 2: Run the pipeline test and verify failure**

Run: `python -m pytest tests/test_pipeline.py -q`

- [ ] **Step 3: Implement orchestration**

For each cabinet: begin run; collect and persist Order Feed using watermark overlap; obtain product IDs; collect funnel, campaign fullstats, and prices; record source row counts; commit raw/watermark state; rebuild and reconcile affected mart hours. Use PostgreSQL advisory lock so overlapping Railway jobs exit successfully without double work.

- [ ] **Step 4: Implement operational commands**

`migrate` applies SQL; `run` executes one hourly cycle; `check` returns nonzero when required sources are stale beyond configured thresholds or the latest run has hard reconciliation errors. Logs contain owner/source/count/status only.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_pipeline.py -q`

Expected: PASS.

Commit: `git commit -am "feat: orchestrate hourly RNP pipeline"`.

---

### Task 9: Railway packaging, runbook, and full verification

**Files:**
- Create: `Dockerfile`
- Create: `railway.json`
- Create: `README.md`
- Modify: `pyproject.toml`

**Interfaces:**
- Railway runs `python -m wb_rnp.cli run` hourly.
- Operators use documented `migrate`, `run`, and `check` commands.

- [ ] **Step 1: Add packaging smoke tests**

Add tests asserting `railway.json` cron is `0 * * * *`, restart policy is `NEVER`, Docker runs as a non-root user, and no documented environment example contains a token value.

- [ ] **Step 2: Implement Railway files**

Use `python:3.13-slim`, install pinned requirements, install the package, create a non-root `app` user, and set `CMD ["python", "-m", "wb_rnp.cli", "run"]`.

- [ ] **Step 3: Write the operations README**

Document required environment variable names for database and three token categories per cabinet, initial migration, local test/run commands, the external `serp` dependency, mart grains, source freshness semantics, formula limitations, and a rollback procedure that stops the cron without deleting raw data.

- [ ] **Step 4: Run complete verification**

Run: `python -m pytest -q`

Expected: all tests PASS.

Run: `python -m compileall src`

Expected: exit code 0.

Run: `python -m wb_rnp.cli --help`

Expected: lists `migrate`, `run`, and `check`.

- [ ] **Step 5: Inspect repository safety**

Run: `git status --short` and `git diff --check`.

Expected: only intended files are present and no whitespace errors are reported.

- [ ] **Step 6: Commit**

Commit: `git commit -am "docs: add Railway deployment runbook"` after staging new deployment and documentation files.

