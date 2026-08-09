# RNP Hourly Marketing Mart Design

## Purpose and Scope

RNP ("Рука на пульсе") is an independent Railway service that collects operational Wildberries marketing data for the `main`, `second`, and `third` seller cabinets and publishes a PostgreSQL mart suitable for a DataLens dashboard.

The service owns collection, normalization, history, reconciliation, and mart publication. Building or configuring the DataLens dashboard is explicitly outside this project.

The existing `wb_serp` Railway project remains independent. RNP does not call the public SERP endpoint and does not duplicate the SERP collector. It reads already published tables in PostgreSQL schema `serp`.

## Reporting Grain and Time

The physical mart `mart.rnp_sku_hour` has exactly one row per:

```text
hour_start_local × owner_id × nm_id
```

`hour_start_local` uses `Asia/Yekaterinburg`. RNP runs hourly. Exact event measures are assigned to event hours; cumulative daily APIs are snapshotted hourly and converted into calculated hourly deltas.

A daily SQL view `mart.rnp_sku_day` supports daily analysis. Flow measures are summed. Cumulative, price, and SERP measures use the last valid observation of the day and are never summed across 24 hours.

## Source Systems

### Order Feed

Endpoint: `POST https://seller-analytics-api.wildberries.ru/api/analytics/v1/order-feed`.

Use an Analytics-category token. Requests use offset pagination. The first page omits `snapshotTime`; all later pages reuse the first response's `snapshotTime`. The collector uses an overlap around its persisted watermark and upserts current order state by `(owner_id, srid)`.

One response order represents one item. Exact hourly order metrics use `createdAt`. Status-hour metrics use `updatedAt`. Both timestamps and the observed status history are retained.

Order revenue is:

```text
ordered_revenue = SUM(sellerPrice)
```

for orders whose `createdAt` falls in the reporting hour. It is not computed from an average price.

### Sales Funnel

Endpoint: `POST https://seller-analytics-api.wildberries.ru/api/analytics/v3/sales-funnel/products/history`.

The API returns daily values and refreshes hourly. RNP reloads the allowed recent window and stores each run as an as-of snapshot. Consecutive same-day snapshots produce calculated hourly deltas for card opens and cart additions. Late WB revisions remain visible; negative deltas are not clamped.

Order Feed is authoritative for order, buyout, cancellation, and return counts. Funnel order values are retained for reconciliation, not used as the primary order fact.

### Advertising

Primary endpoint: `GET https://advert-api.wildberries.ru/adv/v3/fullstats`, with campaign discovery and supporting promotion endpoints as required.

The response is normalized to campaign, day, and `nmId`, then snapshotted hourly. Consecutive observations yield calculated hourly deltas for views, clicks, carts, orders, attributed revenue, and spend. Raw daily totals remain available for reconciliation and late attribution.

### Official Prices

Endpoint: `GET https://discounts-prices-api.wildberries.ru/api/v2/list/goods/filter`.

Hourly snapshots retain base `price`, seller `discountedPrice`, `clubDiscountedPrice`, seller discount, club discount, currency, size, and observation time. At product grain, minimum size prices are used because the SERP product price is also a minimum among sizes.

### SERP PostgreSQL

RNP reads `serp.batches`, `serp.products`, and `serp.query_totals`. A normal day has four external batches around 05:00, 11:00, 17:00, and 23:00 Asia/Yekaterinburg.

SERP is aggregated in two stages:

1. Each `batch_id` is reduced to one row per `nm_id`, aggregating observations across configured search queries without joining sales facts.
2. For every reporting hour, RNP attaches only the latest completed batch available as of that hour.

This prevents four daily batches and multiple search queries from multiplying order or advertising measures.

## PostgreSQL Model

### Core

- `core.dim_cabinet`: owner identifier, timezone, enabled state, and names of token environment variables. No token values are stored.
- `core.dim_product`: `(owner_id, nm_id)` identity plus vendor code, title, brand, and subject metadata.

### Raw

- `raw.order_feed_current`: latest order state keyed by `(owner_id, srid)`.
- `raw.order_feed_status_history`: distinct observed order status changes and first-seen timestamps.
- `raw.funnel_sku_day_snapshot`: immutable as-of daily funnel snapshots.
- `raw.ads_sku_day_snapshot`: immutable campaign and SKU daily advertising snapshots.
- `raw.official_price_snapshot`: immutable official price snapshots by cabinet, product, and size.

### Stage

- `stage.funnel_sku_hour_delta`: changes between consecutive funnel snapshots.
- `stage.ads_sku_hour_delta`: changes between consecutive advertising snapshots.
- `stage.serp_sku_snapshot`: one product row per completed SERP batch.
- `stage.serp_sku_hour_asof`: latest eligible SERP observation per product and hour.
- `stage.price_sku_hour`: aligned official and public product prices.

### Mart and Operations

- `mart.rnp_sku_hour`: physical DataLens-facing hourly mart.
- `mart.rnp_sku_day`: daily view with measure-specific aggregation rules.
- `ops.pipeline_runs`: run state and row counts by source.
- `ops.source_watermarks`: last successfully committed incremental cursor per cabinet and source.
- `ops.data_quality`: reconciliation failures, stale sources, negative revisions, and attribution mismatches.

## Mart Measures

### Exact Order Measures

- Orders and ordered revenue by `createdAt` hour.
- Buyouts, cancellations, returns, and defective returns by order cohort date.
- Buyouts, cancellations, returns, and defective returns by `updatedAt` status hour.
- First observed time for each status and estimated duration from creation to first observed buyout.
- Buyout, cancellation, and return rates with explicit denominators.

### Advertising and Funnel Measures

- Daily cumulative snapshots and calculated hourly deltas for ad views, clicks, carts, attributed orders, attributed revenue, and spend.
- Daily cumulative snapshots and calculated hourly deltas for funnel card opens and carts.
- Advertising CTR, CPC, CPM, and conversion rate.
- `drr_total_orders = ad_spend / ordered_revenue`.
- `drr_ad_orders = ad_spend / ad_attributed_revenue`.
- `overall_cr = orders_qty / funnel_card_opens`.
- `open_to_cart_cr` and `cart_to_order_cr`.

There is no overall marketplace CTR because WB does not expose organic impressions. The dashboard-ready overall measure is CR; CTR is advertising-only.

### Estimated Organic Measures

```text
organic_card_opens_est = funnel_card_opens - ad_clicks
organic_orders_est = order_feed_orders - fullstats_ad_orders
organic_revenue_est = ordered_revenue - fullstats_ad_attributed_revenue
```

The values are estimates because WB source windows and attribution rules differ. Negative results are retained and marked with `attribution_mismatch_flag`; they are never silently replaced with zero.

### Price and SPP Measures

- Official basic, seller-discounted, and club-discounted prices.
- Public SERP price and market average/median price.
- Absolute and percentage gaps from our public price to market average and median.
- Seller and WB Club discounts.
- Estimated public WB discount:

```text
spp_rub_est = official_discounted_price - public_serp_price
spp_percent_est = spp_rub_est / official_discounted_price * 100
```

- Public-to-club price gap and source timestamps.

SPP is explicitly labelled as estimated because the public price can depend on region, WB Club, wallet, and customer conditions.

### SERP Measures

- Average, median, best, worst, and latest position.
- Position change from the preceding available batch.
- Visibility rate and shares in TOP-10, TOP-20, TOP-50, and TOP-100.
- Share of advertised placements.
- Position and price volatility.
- Expected and observed batch counts, last observation time, age, and completeness.

## Incremental Processing and Publication

The hourly run performs:

```text
Order Feed → Funnel → Advertising → Official Prices → read SERP
→ normalize/upsert raw → derive affected hours → build stage
→ reconcile → transactionally publish mart rows
```

Only affected products and hours are rebuilt. Order status updates can invalidate the original order cohort and the current status hour, so both are included in the affected set. Funnel is reloaded for its recent API window; advertising refreshes recent days to capture late attribution.

Raw writes and watermark advancement occur transactionally. A failed collection never advances its watermark. Failure of one source does not erase previous valid values; the mart exposes source freshness and completeness instead.

## Data Quality and Acceptance

Acceptance checks include:

- uniqueness of `(hour_start_local, owner_id, nm_id)`;
- mart order count equals distinct Order Feed `srid` counts for the same creation window;
- mart ordered revenue equals Order Feed `sellerPrice` sums;
- latest daily advertising totals reconcile to normalized `fullstats` totals;
- latest daily funnel totals reconcile to the source snapshot;
- hourly exact order totals sum to daily exact order totals;
- multiple SERP batches and queries never multiply sales or advertising facts;
- stale or missing sources remain visible through freshness fields;
- negative calculated deltas and attribution mismatches create diagnostics.

Tests cover source normalization, fixed-snapshot Order Feed pagination, order status evolution, late revisions, hourly delta calculation, four-batch SERP deduplication, price/SPP formulas, organic estimates, CR/CTR/DRR formulas, mart-key uniqueness, and an end-to-end fixture run for all three cabinets.

## Deployment and Secrets

RNP is deployed as its own Railway service and connects to the PostgreSQL instance containing the external `serp` schema. It runs hourly in `Asia/Yekaterinburg`.

Tokens are supplied only through environment variables, separated by cabinet and API category. Logs, manifests, PostgreSQL rows, Git commits, and test fixtures must never contain token values.

