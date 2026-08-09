# WB RNP — «Рука на пульсе»

Почасовой Railway-процесс собирает маркетинговые данные трёх кабинетов Wildberries и публикует готовую PostgreSQL-витрину для самостоятельного построения дашборда в DataLens.

Проект не строит DataLens-дашборд и не запускает сборщик поисковой выдачи. SERP собирается отдельным проектом `wb_serp`; RNP читает его таблицы `serp.batches`, `serp.products` и `serp.query_totals` из общей PostgreSQL.

## Источники

- Лента заказов `/api/analytics/v1/order-feed`: точные заказы, `sellerPrice`, статусы и две временные оси `createdAt`/`updatedAt`.
- Воронка `/api/analytics/v3/sales-funnel/products/history`: переходы и корзины, сохраняемые как ежечасные снимки дневного накопительного итога.
- Реклама `/adv/v3/fullstats`: показы, клики, корзины, заказы, расход и атрибутированная выручка.
- Цены `/api/v2/list/goods/filter`: базовая, продавецкая и клубная цены по размерам.
- Внешняя схема `serp`: позиции, рекламный признак, публичные и рыночные цены.

## Результат

- `mart.rnp_sku_hour`: одна строка на `час × кабинет × nmId`.
- `mart.rnp_sku_day`: дневное представление. Потоки суммируются; цена, СПП, накопительные и SERP-показатели берутся из последнего доступного часа.
- `ops.pipeline_runs`, `ops.source_watermarks`, `ops.data_quality`: эксплуатационное состояние.

Публичные SERP-данные сначала агрегируются до одной строки товара внутри батча, затем на час выбирается последний завершённый батч. Четыре SERP-батча в сутки не размножают заказы или рекламные расходы.

## Переменные Railway

Общие:

```text
DATABASE_URL
RNP_CABINETS
RNP_TIMEZONE
RNP_WATERMARK_OVERLAP_HOURS
```

По кабинетам:

```text
WB_ANALYTICS_TOKEN_MAIN
WB_PROMOTION_TOKEN_MAIN
WB_PRICES_TOKEN_MAIN
WB_ANALYTICS_TOKEN_SECOND
WB_PROMOTION_TOKEN_SECOND
WB_PRICES_TOKEN_SECOND
WB_ANALYTICS_TOKEN_THIRD
WB_PROMOTION_TOKEN_THIRD
WB_PRICES_TOKEN_THIRD
```

Рекомендуемые несекретные значения: `RNP_CABINETS=main,second,third`, `RNP_TIMEZONE=Asia/Yekaterinburg`, `RNP_WATERMARK_OVERLAP_HOURS=2`. Значения токенов нельзя писать в Git, логи или PostgreSQL.

## Команды

```powershell
python -m wb_rnp.cli migrate
python -m wb_rnp.cli run
python -m wb_rnp.cli check
python -m pytest -q
```

Перед первым cron-запуском выполните `migrate`. Railway запускает `run` каждый час; advisory lock не позволяет двум запускам пересечься.

## Интерпретация метрик

- `ordered_revenue = SUM(sellerPrice)` по часу `createdAt`.
- Заказы и выручка точные; часовые показатели воронки и рекламы являются разницами соседних дневных снимков.
- Отрицательные дельты WB не обнуляются и получают `revision_flag`.
- Органика оценивается разницей общей и рекламной воронки; отрицательные значения получают `attribution_mismatch_flag`.
- Общий CTR отсутствует, потому что WB не отдаёт органические показы. `ad_ctr` относится только к рекламе; `overall_cr` равен заказам, делённым на переходы в карточку.
- `spp_percent_est` рассчитывается между минимальной официальной ценой после скидки продавца и минимальной публичной SERP-ценой. Это оценка, зависящая от региона и условий покупателя.

## Восстановление и остановка

Для безопасной остановки отключите Railway cron. Не удаляйте raw-таблицы: после исправления конфигурации повторный `run` продолжит работу от сохранённых watermarks и пересоберёт затронутые часы. Если источник временно недоступен, предыдущие значения остаются в БД, а свежесть видна в витрине и `ops`.

