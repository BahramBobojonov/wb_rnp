CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS stage;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS ops;
-- statement-breakpoint
CREATE TABLE IF NOT EXISTS ops.schema_migrations (
    version text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS core.dim_cabinet (
    owner_id text PRIMARY KEY,
    timezone text NOT NULL DEFAULT 'Asia/Yekaterinburg',
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS core.dim_product (
    owner_id text NOT NULL,
    nm_id bigint NOT NULL,
    vendor_code text,
    title text,
    brand text,
    subject_id bigint,
    subject_name text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, nm_id)
);
-- statement-breakpoint
CREATE TABLE IF NOT EXISTS raw.order_feed_current (
    owner_id text NOT NULL,
    srid text NOT NULL,
    nm_id bigint NOT NULL,
    chrt_id bigint NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    status text NOT NULL,
    cancel_type text,
    seller_price numeric(18,2) NOT NULL,
    warehouse_name text NOT NULL,
    warehouse_region text NOT NULL,
    is_mp boolean NOT NULL,
    destination_city text NOT NULL,
    destination_district text NOT NULL,
    is_b2b boolean NOT NULL,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_payload jsonb,
    PRIMARY KEY (owner_id, srid)
);
CREATE INDEX IF NOT EXISTS order_feed_owner_updated_idx
    ON raw.order_feed_current (owner_id, updated_at);
CREATE INDEX IF NOT EXISTS order_feed_owner_nm_created_idx
    ON raw.order_feed_current (owner_id, nm_id, created_at);
CREATE TABLE IF NOT EXISTS raw.order_feed_status_history (
    owner_id text NOT NULL,
    srid text NOT NULL,
    nm_id bigint NOT NULL,
    status text NOT NULL,
    updated_at timestamptz NOT NULL,
    first_seen_at timestamptz NOT NULL,
    raw_payload jsonb,
    PRIMARY KEY (owner_id, srid, status, updated_at)
);
-- statement-breakpoint
CREATE TABLE IF NOT EXISTS raw.funnel_sku_day_snapshot (
    owner_id text NOT NULL,
    nm_id bigint NOT NULL,
    business_date date NOT NULL,
    observed_at timestamptz NOT NULL,
    open_count bigint,
    cart_count bigint,
    order_count bigint,
    order_sum numeric(18,2),
    buyout_count bigint,
    buyout_sum numeric(18,2),
    currency text,
    raw_payload jsonb,
    PRIMARY KEY (owner_id, nm_id, business_date, observed_at)
);
CREATE INDEX IF NOT EXISTS funnel_owner_nm_date_idx
    ON raw.funnel_sku_day_snapshot (owner_id, nm_id, business_date);
CREATE TABLE IF NOT EXISTS raw.ads_sku_day_snapshot (
    owner_id text NOT NULL,
    advert_id bigint NOT NULL,
    nm_id bigint NOT NULL,
    business_date date NOT NULL,
    observed_at timestamptz NOT NULL,
    views bigint,
    clicks bigint,
    carts bigint,
    orders bigint,
    spend numeric(18,2),
    attributed_revenue numeric(18,2),
    raw_payload jsonb,
    PRIMARY KEY (owner_id, advert_id, nm_id, business_date, observed_at)
);
CREATE INDEX IF NOT EXISTS ads_owner_nm_date_idx
    ON raw.ads_sku_day_snapshot (owner_id, nm_id, business_date);
CREATE TABLE IF NOT EXISTS raw.official_price_snapshot (
    owner_id text NOT NULL,
    nm_id bigint NOT NULL,
    size_id bigint NOT NULL,
    observed_at timestamptz NOT NULL,
    basic_price numeric(18,2),
    discounted_price numeric(18,2),
    club_discounted_price numeric(18,2),
    seller_discount numeric(18,6),
    club_discount numeric(18,6),
    currency text,
    tech_size_name text,
    raw_payload jsonb,
    PRIMARY KEY (owner_id, nm_id, size_id, observed_at)
);
CREATE INDEX IF NOT EXISTS prices_owner_nm_observed_idx
    ON raw.official_price_snapshot (owner_id, nm_id, observed_at);
-- statement-breakpoint
CREATE TABLE IF NOT EXISTS stage.funnel_sku_hour_delta (
    hour_start_local timestamptz NOT NULL,
    owner_id text NOT NULL,
    nm_id bigint NOT NULL,
    open_count_delta bigint,
    cart_count_delta bigint,
    observed_at timestamptz NOT NULL,
    revision_flag boolean NOT NULL DEFAULT false,
    PRIMARY KEY (hour_start_local, owner_id, nm_id)
);
CREATE TABLE IF NOT EXISTS stage.ads_sku_hour_delta (
    hour_start_local timestamptz NOT NULL,
    owner_id text NOT NULL,
    nm_id bigint NOT NULL,
    views_delta bigint,
    clicks_delta bigint,
    carts_delta bigint,
    orders_delta bigint,
    spend_delta numeric(18,2),
    attributed_revenue_delta numeric(18,2),
    observed_at timestamptz NOT NULL,
    revision_flag boolean NOT NULL DEFAULT false,
    PRIMARY KEY (hour_start_local, owner_id, nm_id)
);
CREATE TABLE IF NOT EXISTS stage.serp_sku_snapshot (
    batch_id text NOT NULL,
    observed_at timestamptz NOT NULL,
    nm_id bigint NOT NULL,
    avg_position numeric(18,6), median_position numeric(18,6),
    best_position integer, worst_position integer, latest_position integer,
    top10_share numeric(18,6), top20_share numeric(18,6),
    top50_share numeric(18,6), top100_share numeric(18,6),
    advert_share numeric(18,6), public_price numeric(18,2),
    market_avg_price numeric(18,2), market_median_price numeric(18,2),
    query_count integer, queries_expected integer, PRIMARY KEY (batch_id, nm_id)
);
-- statement-breakpoint
CREATE TABLE IF NOT EXISTS mart.rnp_sku_hour (
    hour_start_local timestamptz NOT NULL,
    owner_id text NOT NULL,
    nm_id bigint NOT NULL,
    orders_qty bigint NOT NULL DEFAULT 0,
    ordered_revenue numeric(18,2) NOT NULL DEFAULT 0,
    buyouts_by_order_qty bigint NOT NULL DEFAULT 0,
    buyouts_by_order_revenue numeric(18,2) NOT NULL DEFAULT 0,
    cancels_by_order_qty bigint NOT NULL DEFAULT 0,
    returns_by_order_qty bigint NOT NULL DEFAULT 0,
    defective_returns_by_order_qty bigint NOT NULL DEFAULT 0,
    avg_hours_to_buyout numeric(18,6),
    buyouts_by_status_qty bigint NOT NULL DEFAULT 0,
    cancels_by_status_qty bigint NOT NULL DEFAULT 0,
    returns_by_status_qty bigint NOT NULL DEFAULT 0,
    defective_returns_by_status_qty bigint NOT NULL DEFAULT 0,
    funnel_open_count_cumulative bigint,
    funnel_cart_count_cumulative bigint,
    funnel_open_count_delta bigint,
    funnel_cart_count_delta bigint,
    ad_views_cumulative bigint, ad_clicks_cumulative bigint,
    ad_carts_cumulative bigint, ad_orders_cumulative bigint,
    ad_spend_cumulative numeric(18,2), ad_revenue_cumulative numeric(18,2),
    ad_views_delta bigint, ad_clicks_delta bigint, ad_carts_delta bigint,
    ad_orders_delta bigint, ad_spend_delta numeric(18,2),
    ad_revenue_delta numeric(18,2),
    organic_card_opens_est bigint, organic_orders_est bigint,
    organic_revenue_est numeric(18,2),
    overall_cr numeric(18,6), ad_ctr numeric(18,6),
    drr_total_orders numeric(18,6), drr_ad_orders numeric(18,6),
    official_basic_price numeric(18,2),
    official_discounted_price numeric(18,2),
    official_club_price numeric(18,2), public_serp_price numeric(18,2),
    spp_rub_est numeric(18,2), spp_percent_est numeric(18,6),
    market_avg_price numeric(18,2), market_median_price numeric(18,2),
    market_avg_gap numeric(18,2), market_median_gap numeric(18,2),
    market_avg_gap_percent numeric(18,6), market_median_gap_percent numeric(18,6),
    serp_avg_position numeric(18,6), serp_median_position numeric(18,6),
    serp_best_position integer, serp_worst_position integer,
    serp_latest_position integer, serp_top10_share numeric(18,6),
    serp_top20_share numeric(18,6), serp_top50_share numeric(18,6),
    serp_top100_share numeric(18,6), serp_advert_share numeric(18,6),
    serp_query_visibility_rate numeric(18,6),
    serp_batches_expected integer, serp_batches_observed integer,
    serp_position_volatility numeric(18,6), serp_price_volatility numeric(18,6),
    order_feed_observed_at timestamptz, funnel_observed_at timestamptz,
    ads_observed_at timestamptz, price_observed_at timestamptz,
    serp_observed_at timestamptz, serp_age_hours numeric(18,6),
    revision_flag boolean NOT NULL DEFAULT false,
    attribution_mismatch_flag boolean NOT NULL DEFAULT false,
    data_complete boolean NOT NULL DEFAULT false,
    rebuilt_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (hour_start_local, owner_id, nm_id)
);
-- statement-breakpoint
CREATE TABLE IF NOT EXISTS ops.pipeline_runs (
    run_id uuid PRIMARY KEY,
    scheduled_hour timestamptz NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status text NOT NULL,
    source_counts jsonb NOT NULL DEFAULT '{}'::jsonb,
    error text
);
CREATE TABLE IF NOT EXISTS ops.source_watermarks (
    owner_id text NOT NULL,
    source_name text NOT NULL,
    watermark_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, source_name)
);
CREATE TABLE IF NOT EXISTS ops.data_quality (
    issue_id bigserial PRIMARY KEY,
    run_id uuid,
    owner_id text,
    hour_start_local timestamptz,
    source_name text NOT NULL,
    severity text NOT NULL,
    issue_code text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
