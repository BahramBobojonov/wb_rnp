from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


REBUILD_SQL = r"""
WITH spine AS (
    SELECT h.hour_start_local, p.owner_id, p.nm_id
      FROM temp_affected_hours h
      JOIN core.dim_product p ON p.owner_id = h.owner_id
), status_flags AS (
    SELECT owner_id, srid,
           bool_or(status = 'buyout') AS was_buyout,
           bool_or(status = 'cancel') AS was_cancel,
           bool_or(status = 'return') AS was_return,
           bool_or(status = 'returnDefective') AS was_defective_return,
           min(updated_at) FILTER (WHERE status = 'buyout') AS first_buyout_at
      FROM raw.order_feed_status_history GROUP BY owner_id, srid
),
orders_created AS (
    SELECT date_trunc('hour', created_at AT TIME ZONE 'Asia/Yekaterinburg')
               AT TIME ZONE 'Asia/Yekaterinburg' AS hour_start_local,
           o.owner_id, o.nm_id, count(*) AS orders_qty, sum(seller_price) AS ordered_revenue,
           count(*) FILTER (WHERE sf.was_buyout) AS buyouts_by_order_qty,
           coalesce(sum(seller_price) FILTER (WHERE sf.was_buyout), 0) AS buyouts_by_order_revenue,
           count(*) FILTER (WHERE sf.was_cancel) AS cancels_by_order_qty,
           count(*) FILTER (WHERE sf.was_return) AS returns_by_order_qty,
           count(*) FILTER (WHERE sf.was_defective_return) AS defective_returns_by_order_qty,
           avg(extract(epoch FROM (sf.first_buyout_at - o.created_at)) / 3600.0)
               FILTER (WHERE sf.first_buyout_at IS NOT NULL) AS avg_hours_to_buyout,
           max(last_seen_at) AS observed_at
      FROM raw.order_feed_current o
      LEFT JOIN status_flags sf USING (owner_id, srid)
     GROUP BY 1, 2, 3
),
status_events AS (
    SELECT date_trunc('hour', updated_at AT TIME ZONE 'Asia/Yekaterinburg')
               AT TIME ZONE 'Asia/Yekaterinburg' AS hour_start_local,
           owner_id, nm_id,
           count(*) FILTER (WHERE status = 'buyout') AS buyouts_qty,
           count(*) FILTER (WHERE status = 'cancel') AS cancels_qty,
           count(*) FILTER (WHERE status = 'return') AS returns_qty,
           count(*) FILTER (WHERE status = 'returnDefective') AS defective_returns_qty
      FROM raw.order_feed_status_history
     GROUP BY 1, 2, 3
),
ads_latest AS (
    SELECT s.hour_start_local, s.owner_id, s.nm_id,
           sum(x.views) AS views, sum(x.clicks) AS clicks, sum(x.carts) AS carts,
           sum(x.orders) AS orders, sum(x.spend) AS spend,
           sum(x.attributed_revenue) AS attributed_revenue, max(x.observed_at) AS observed_at
      FROM spine s
      LEFT JOIN LATERAL (
          SELECT DISTINCT ON (a.advert_id) a.advert_id, a.views, a.clicks, a.carts,
                 a.orders, a.spend, a.attributed_revenue, a.observed_at
            FROM raw.ads_sku_day_snapshot a
           WHERE a.owner_id = s.owner_id AND a.nm_id = s.nm_id
             AND a.business_date = (s.hour_start_local AT TIME ZONE 'Asia/Yekaterinburg')::date
             AND a.observed_at < s.hour_start_local + interval '1 hour'
           ORDER BY a.advert_id, a.observed_at DESC
      ) x ON true
     GROUP BY 1, 2, 3
)
INSERT INTO mart.rnp_sku_hour (
    hour_start_local, owner_id, nm_id, orders_qty, ordered_revenue,
    buyouts_by_order_qty, buyouts_by_order_revenue, cancels_by_order_qty,
    returns_by_order_qty, defective_returns_by_order_qty, avg_hours_to_buyout,
    buyouts_by_status_qty, cancels_by_status_qty, returns_by_status_qty,
    defective_returns_by_status_qty, funnel_open_count_cumulative,
    funnel_cart_count_cumulative, funnel_open_count_delta, funnel_cart_count_delta,
    ad_views_cumulative, ad_clicks_cumulative, ad_carts_cumulative,
    ad_orders_cumulative, ad_spend_cumulative, ad_revenue_cumulative,
    ad_views_delta, ad_clicks_delta, ad_carts_delta, ad_orders_delta,
    ad_spend_delta, ad_revenue_delta, organic_card_opens_est, organic_orders_est,
    organic_revenue_est, overall_cr, ad_ctr, drr_total_orders, drr_ad_orders,
    official_basic_price, official_discounted_price, official_club_price,
    public_serp_price, spp_rub_est, spp_percent_est, market_avg_price,
    market_median_price, market_avg_gap, market_median_gap,
    market_avg_gap_percent, market_median_gap_percent,
    serp_avg_position,
    serp_median_position, serp_best_position, serp_worst_position,
    serp_latest_position, serp_top10_share, serp_top20_share, serp_top50_share,
    serp_top100_share, serp_advert_share, serp_query_visibility_rate,
    serp_batches_expected, serp_batches_observed, serp_position_volatility,
    serp_price_volatility, order_feed_observed_at,
    funnel_observed_at, ads_observed_at, price_observed_at, serp_observed_at,
    serp_age_hours, revision_flag, attribution_mismatch_flag, data_complete, rebuilt_at
)
SELECT s.hour_start_local, s.owner_id, s.nm_id,
       coalesce(o.orders_qty, 0), coalesce(o.ordered_revenue, 0),
       coalesce(o.buyouts_by_order_qty, 0), coalesce(o.buyouts_by_order_revenue, 0),
       coalesce(o.cancels_by_order_qty, 0), coalesce(o.returns_by_order_qty, 0),
       coalesce(o.defective_returns_by_order_qty, 0), o.avg_hours_to_buyout,
       coalesce(se.buyouts_qty, 0), coalesce(se.cancels_qty, 0),
       coalesce(se.returns_qty, 0), coalesce(se.defective_returns_qty, 0),
       f.open_count, f.cart_count, fd.open_count_delta, fd.cart_count_delta,
       a.views, a.clicks, a.carts, a.orders, a.spend, a.attributed_revenue,
       ad.views_delta, ad.clicks_delta, ad.carts_delta, ad.orders_delta,
       ad.spend_delta, ad.attributed_revenue_delta,
       CASE WHEN fd.open_count_delta IS NULL OR ad.clicks_delta IS NULL THEN NULL
            ELSE fd.open_count_delta - ad.clicks_delta END,
       CASE WHEN ad.orders_delta IS NULL THEN NULL ELSE coalesce(o.orders_qty, 0) - ad.orders_delta END,
       CASE WHEN ad.attributed_revenue_delta IS NULL THEN NULL
            ELSE coalesce(o.ordered_revenue, 0) - ad.attributed_revenue_delta END,
       100.0 * coalesce(o.orders_qty, 0) / nullif(fd.open_count_delta, 0),
       100.0 * ad.clicks_delta / nullif(ad.views_delta, 0),
       100.0 * ad.spend_delta / nullif(o.ordered_revenue, 0),
       100.0 * ad.spend_delta / nullif(ad.attributed_revenue_delta, 0),
       pr.basic_price, pr.discounted_price, pr.club_price, sp.public_price,
       pr.discounted_price - sp.public_price,
       100.0 * (pr.discounted_price - sp.public_price) / nullif(pr.discounted_price, 0),
       sp.market_avg_price, sp.market_median_price,
       sp.public_price - sp.market_avg_price, sp.public_price - sp.market_median_price,
       100.0 * (sp.public_price - sp.market_avg_price) / nullif(sp.market_avg_price, 0),
       100.0 * (sp.public_price - sp.market_median_price) / nullif(sp.market_median_price, 0),
       sp.avg_position, sp.median_position, sp.best_position, sp.worst_position,
       sp.latest_position, sp.top10_share, sp.top20_share, sp.top50_share,
       sp.top100_share, sp.advert_share,
       1.0 * sp.query_count / nullif(sp.queries_expected, 0),
       4, sd.batches_observed, sd.position_volatility, sd.price_volatility,
       wo.watermark_at, wf.watermark_at, wa.watermark_at,
       wp.watermark_at, sp.observed_at,
       extract(epoch FROM (s.hour_start_local + interval '1 hour' - sp.observed_at)) / 3600.0,
       coalesce(fd.revision_flag, false) OR coalesce(ad.revision_flag, false),
       coalesce(
           (fd.open_count_delta - ad.clicks_delta < 0)
            OR (coalesce(o.orders_qty, 0) - ad.orders_delta < 0)
            OR (coalesce(o.ordered_revenue, 0) - ad.attributed_revenue_delta < 0),
           false
       ),
       coalesce(
           wo.watermark_at IS NOT NULL AND wf.watermark_at IS NOT NULL
            AND wa.watermark_at IS NOT NULL AND wp.watermark_at IS NOT NULL
            AND sp.observed_at IS NOT NULL,
           false
       ),
       now()
  FROM spine s
  LEFT JOIN orders_created o USING (hour_start_local, owner_id, nm_id)
  LEFT JOIN status_events se USING (hour_start_local, owner_id, nm_id)
  LEFT JOIN LATERAL (
      SELECT x.open_count, x.cart_count, x.observed_at
        FROM raw.funnel_sku_day_snapshot x
       WHERE x.owner_id = s.owner_id AND x.nm_id = s.nm_id
         AND x.business_date = (s.hour_start_local AT TIME ZONE 'Asia/Yekaterinburg')::date
         AND x.observed_at < s.hour_start_local + interval '1 hour'
       ORDER BY x.observed_at DESC LIMIT 1
  ) f ON true
  LEFT JOIN stage.funnel_sku_hour_delta fd USING (hour_start_local, owner_id, nm_id)
  LEFT JOIN ads_latest a USING (hour_start_local, owner_id, nm_id)
  LEFT JOIN stage.ads_sku_hour_delta ad USING (hour_start_local, owner_id, nm_id)
  LEFT JOIN LATERAL (
      SELECT min(x.basic_price) AS basic_price, min(x.discounted_price) AS discounted_price,
             min(x.club_discounted_price) AS club_price, max(x.observed_at) AS observed_at
        FROM (
            SELECT DISTINCT ON (p.size_id) p.* FROM raw.official_price_snapshot p
             WHERE p.owner_id = s.owner_id AND p.nm_id = s.nm_id
               AND p.observed_at < s.hour_start_local + interval '1 hour'
             ORDER BY p.size_id, p.observed_at DESC
        ) x
  ) pr ON true
  LEFT JOIN LATERAL (
      SELECT x.* FROM stage.serp_sku_snapshot x
       WHERE x.nm_id = s.nm_id AND x.observed_at < s.hour_start_local + interval '1 hour'
       ORDER BY x.observed_at DESC LIMIT 1
  ) sp ON true
  LEFT JOIN LATERAL (
      SELECT count(DISTINCT x.batch_id) AS batches_observed,
             stddev_pop(x.avg_position) AS position_volatility,
             stddev_pop(x.public_price) AS price_volatility
        FROM stage.serp_sku_snapshot x
       WHERE x.nm_id = s.nm_id
         AND (x.observed_at AT TIME ZONE 'Asia/Yekaterinburg')::date =
             (s.hour_start_local AT TIME ZONE 'Asia/Yekaterinburg')::date
         AND x.observed_at < s.hour_start_local + interval '1 hour'
  ) sd ON true
  LEFT JOIN ops.source_watermarks wo
    ON wo.owner_id=s.owner_id AND wo.source_name='order_feed'
  LEFT JOIN ops.source_watermarks wf
    ON wf.owner_id=s.owner_id AND wf.source_name='funnel'
  LEFT JOIN ops.source_watermarks wa
    ON wa.owner_id=s.owner_id AND wa.source_name='advertising'
  LEFT JOIN ops.source_watermarks wp
    ON wp.owner_id=s.owner_id AND wp.source_name='prices'
ON CONFLICT (hour_start_local, owner_id, nm_id) DO UPDATE SET
    orders_qty = excluded.orders_qty, ordered_revenue = excluded.ordered_revenue,
    buyouts_by_order_qty = excluded.buyouts_by_order_qty,
    buyouts_by_order_revenue = excluded.buyouts_by_order_revenue,
    cancels_by_order_qty = excluded.cancels_by_order_qty,
    returns_by_order_qty = excluded.returns_by_order_qty,
    defective_returns_by_order_qty = excluded.defective_returns_by_order_qty,
    avg_hours_to_buyout = excluded.avg_hours_to_buyout,
    buyouts_by_status_qty = excluded.buyouts_by_status_qty,
    cancels_by_status_qty = excluded.cancels_by_status_qty,
    returns_by_status_qty = excluded.returns_by_status_qty,
    defective_returns_by_status_qty = excluded.defective_returns_by_status_qty,
    funnel_open_count_cumulative = excluded.funnel_open_count_cumulative,
    funnel_cart_count_cumulative = excluded.funnel_cart_count_cumulative,
    funnel_open_count_delta = excluded.funnel_open_count_delta,
    funnel_cart_count_delta = excluded.funnel_cart_count_delta,
    ad_views_cumulative = excluded.ad_views_cumulative,
    ad_clicks_cumulative = excluded.ad_clicks_cumulative,
    ad_carts_cumulative = excluded.ad_carts_cumulative,
    ad_orders_cumulative = excluded.ad_orders_cumulative,
    ad_spend_cumulative = excluded.ad_spend_cumulative,
    ad_revenue_cumulative = excluded.ad_revenue_cumulative,
    ad_views_delta = excluded.ad_views_delta, ad_clicks_delta = excluded.ad_clicks_delta,
    ad_carts_delta = excluded.ad_carts_delta, ad_orders_delta = excluded.ad_orders_delta,
    ad_spend_delta = excluded.ad_spend_delta, ad_revenue_delta = excluded.ad_revenue_delta,
    organic_card_opens_est = excluded.organic_card_opens_est,
    organic_orders_est = excluded.organic_orders_est,
    organic_revenue_est = excluded.organic_revenue_est,
    overall_cr = excluded.overall_cr, ad_ctr = excluded.ad_ctr,
    drr_total_orders = excluded.drr_total_orders, drr_ad_orders = excluded.drr_ad_orders,
    official_basic_price = excluded.official_basic_price,
    official_discounted_price = excluded.official_discounted_price,
    official_club_price = excluded.official_club_price,
    public_serp_price = excluded.public_serp_price, spp_rub_est = excluded.spp_rub_est,
    spp_percent_est = excluded.spp_percent_est, market_avg_price = excluded.market_avg_price,
    market_median_price = excluded.market_median_price,
    market_avg_gap = excluded.market_avg_gap, market_median_gap = excluded.market_median_gap,
    market_avg_gap_percent = excluded.market_avg_gap_percent,
    market_median_gap_percent = excluded.market_median_gap_percent,
    serp_avg_position = excluded.serp_avg_position,
    serp_median_position = excluded.serp_median_position,
    serp_best_position = excluded.serp_best_position,
    serp_worst_position = excluded.serp_worst_position,
    serp_latest_position = excluded.serp_latest_position,
    serp_top10_share = excluded.serp_top10_share, serp_top20_share = excluded.serp_top20_share,
    serp_top50_share = excluded.serp_top50_share, serp_top100_share = excluded.serp_top100_share,
    serp_advert_share = excluded.serp_advert_share,
    serp_query_visibility_rate = excluded.serp_query_visibility_rate,
    serp_batches_expected = excluded.serp_batches_expected,
    serp_batches_observed = excluded.serp_batches_observed,
    serp_position_volatility = excluded.serp_position_volatility,
    serp_price_volatility = excluded.serp_price_volatility,
    order_feed_observed_at = excluded.order_feed_observed_at,
    funnel_observed_at = excluded.funnel_observed_at, ads_observed_at = excluded.ads_observed_at,
    price_observed_at = excluded.price_observed_at, serp_observed_at = excluded.serp_observed_at,
    serp_age_hours = excluded.serp_age_hours, revision_flag = excluded.revision_flag,
    attribution_mismatch_flag = excluded.attribution_mismatch_flag,
    data_complete = excluded.data_complete, rebuilt_at = excluded.rebuilt_at
"""


DAILY_VIEW_SQL = r"""
CREATE OR REPLACE VIEW mart.rnp_sku_day AS
SELECT (hour_start_local AT TIME ZONE 'Asia/Yekaterinburg')::date AS business_date,
       owner_id, nm_id,
       sum(orders_qty) AS orders_qty,
       sum(ordered_revenue) AS ordered_revenue,
       sum(buyouts_by_order_qty) AS buyouts_by_order_qty,
       sum(buyouts_by_order_revenue) AS buyouts_by_order_revenue,
       sum(cancels_by_order_qty) AS cancels_by_order_qty,
       sum(returns_by_order_qty) AS returns_by_order_qty,
       sum(defective_returns_by_order_qty) AS defective_returns_by_order_qty,
       sum(avg_hours_to_buyout * buyouts_by_order_qty) / nullif(sum(buyouts_by_order_qty), 0)
           AS avg_hours_to_buyout,
       sum(buyouts_by_status_qty) AS buyouts_by_status_qty,
       sum(cancels_by_status_qty) AS cancels_by_status_qty,
       sum(funnel_open_count_delta) AS funnel_open_count_delta,
       sum(funnel_cart_count_delta) AS funnel_cart_count_delta,
       sum(ad_views_delta) AS ad_views_delta,
       sum(ad_clicks_delta) AS ad_clicks_delta,
       sum(ad_orders_delta) AS ad_orders_delta,
       sum(ad_spend_delta) AS ad_spend_delta,
       sum(ad_revenue_delta) AS ad_revenue_delta,
       (array_agg(public_serp_price ORDER BY hour_start_local DESC)
          FILTER (WHERE public_serp_price IS NOT NULL))[1] AS public_serp_price,
       (array_agg(official_discounted_price ORDER BY hour_start_local DESC)
          FILTER (WHERE official_discounted_price IS NOT NULL))[1] AS official_discounted_price,
       (array_agg(spp_percent_est ORDER BY hour_start_local DESC)
          FILTER (WHERE spp_percent_est IS NOT NULL))[1] AS spp_percent_est,
       (array_agg(market_avg_gap_percent ORDER BY hour_start_local DESC)
          FILTER (WHERE market_avg_gap_percent IS NOT NULL))[1] AS market_avg_gap_percent,
       (array_agg(market_median_gap_percent ORDER BY hour_start_local DESC)
          FILTER (WHERE market_median_gap_percent IS NOT NULL))[1] AS market_median_gap_percent,
       (array_agg(serp_avg_position ORDER BY hour_start_local DESC)
          FILTER (WHERE serp_avg_position IS NOT NULL))[1] AS serp_avg_position,
       (array_agg(serp_median_position ORDER BY hour_start_local DESC)
          FILTER (WHERE serp_median_position IS NOT NULL))[1] AS serp_median_position,
       (array_agg(serp_query_visibility_rate ORDER BY hour_start_local DESC)
          FILTER (WHERE serp_query_visibility_rate IS NOT NULL))[1] AS serp_query_visibility_rate,
       (array_agg(serp_batches_observed ORDER BY hour_start_local DESC)
          FILTER (WHERE serp_batches_observed IS NOT NULL))[1] AS serp_batches_observed,
       (array_agg(serp_position_volatility ORDER BY hour_start_local DESC)
          FILTER (WHERE serp_position_volatility IS NOT NULL))[1] AS serp_position_volatility,
       (array_agg(serp_price_volatility ORDER BY hour_start_local DESC)
          FILTER (WHERE serp_price_volatility IS NOT NULL))[1] AS serp_price_volatility,
       bool_or(revision_flag) AS revision_flag,
       bool_or(attribution_mismatch_flag) AS attribution_mismatch_flag,
       bool_and(data_complete) AS data_complete,
       max(rebuilt_at) AS rebuilt_at
  FROM mart.rnp_sku_hour
 GROUP BY 1, 2, 3
"""


RECONCILE_SQL = r"""
WITH source AS (
    SELECT t.owner_id, t.hour_start_local, count(DISTINCT srid) AS orders_qty,
           coalesce(sum(seller_price), 0) AS ordered_revenue
      FROM temp_affected_hours t
      LEFT JOIN raw.order_feed_current o
        ON o.owner_id = t.owner_id
       AND date_trunc('hour', o.created_at AT TIME ZONE 'Asia/Yekaterinburg')
             AT TIME ZONE 'Asia/Yekaterinburg' = t.hour_start_local
     GROUP BY 1, 2
), mart_totals AS (
    SELECT t.owner_id, t.hour_start_local, coalesce(sum(orders_qty), 0) AS orders_qty,
           coalesce(sum(ordered_revenue), 0) AS ordered_revenue
      FROM temp_affected_hours t
      LEFT JOIN mart.rnp_sku_hour m USING (owner_id, hour_start_local)
     GROUP BY 1, 2
)
SELECT s.owner_id, s.hour_start_local, s.orders_qty, m.orders_qty,
       s.ordered_revenue, m.ordered_revenue
  FROM source s JOIN mart_totals m USING (owner_id, hour_start_local)
 WHERE s.orders_qty <> m.orders_qty OR s.ordered_revenue <> m.ordered_revenue
"""


@dataclass(frozen=True)
class BuildResult:
    affected_hours: int


class MartBuilder:
    def rebuild_hours(self, connection, affected_hours: set[tuple[str, datetime]]) -> BuildResult:
        if not affected_hours:
            return BuildResult(0)
        connection.execute(
            "CREATE TEMP TABLE temp_affected_hours (owner_id text, hour_start_local timestamptz, PRIMARY KEY (owner_id, hour_start_local)) ON COMMIT DROP"
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO temp_affected_hours (owner_id, hour_start_local) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                sorted(affected_hours),
            )
        connection.execute(REBUILD_SQL)
        connection.execute(DAILY_VIEW_SQL)
        return BuildResult(len(affected_hours))

    def reconcile(self, connection) -> list[tuple]:
        return list(connection.execute(RECONCILE_SQL).fetchall())
