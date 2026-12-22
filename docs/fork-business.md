# Business module

Costs, prices and production history for 3D-printed figurines, on top of the
prints Bambuddy already records. Backend: `backend/app/business/`. All routes
are under `/api/v1/business` and need an admin (or authentication off).

## How a cost is built

1. **Print (plate) cost** = filament + electricity + machine wear.
   - Filament: grams × EUR/kg per filament. EUR/kg comes from the roll price
     entered for the spool (total paid ÷ roll grams), else the spool's
     upstream `cost_per_kg`, else the default rate.
   - Electricity: the smart plug's measured kWh, else printer power (kW) ×
     hours, × EUR/kWh.
   - Machine wear: hours × EUR/h.
2. **Failed and cancelled prints** are a general expense of the month. They
   cannot be assigned to products and do not raise any piece cost.
3. **Plate split**: a completed print is assigned to one or more products
   with good and rejected pieces. Each product's share follows its grams:
   pieces (good + rejected) × the product's reference grams per piece, or a
   grams value edited by hand. Shares always add up exactly to the print cost.
4. **Cost per good piece** = share ÷ good pieces (rejected pieces make the good
   ones dearer) + labour (minutes per piece × EUR/h) + extras per piece.
   A product's cost is the weighted average of its last N production runs
   (N = `cost_window`, default 5).
5. **Price** = cost × multiplier (global, or per product), rounded up by the
   rounding rule (`none`, `up_0_50`, `up_1`, `end_90`, `end_95`), unless a
   manual price is set. Margin = price − cost, and margin ÷ price in %.

All amounts are `Decimal`, stored as integers of 1/10,000 EUR (`Money`
type), and sent as strings in JSON (`"12.50"`). Inputs accept `"12,5"`.

## Rates

Rates are versioned rows of `biz_rate_set`; saving creates a new row. Every
print stores the `rate_set_id` and the amounts it was computed with, so later
changes never alter past records. The first read seeds the rates from the
upstream settings `default_filament_cost` and `energy_cost_per_kwh`.

## Tables

| Table | Holds |
| --- | --- |
| `biz_schema_version` | Fork schema version (see `migrations.py`) |
| `biz_rate_set` | Versioned rates |
| `biz_spool_price` | Total roll price per upstream spool |
| `biz_print`, `biz_print_filament` | Prints with frozen costs, grams per filament |
| `biz_product`, `biz_product_extra` | Catalogue, per-piece extras |
| `biz_allocation` | Plate split: product, good, rejected, grams, cost share |

Upstream rows are referenced by plain ids (`print_log_entry_id`,
`upstream_archive_ref`, `spool_id`, `spool_ref`), never by foreign keys.

## Importing prints

`POST /prints/import` copies every finished (`completed`), `failed` and
cancelled (`cancelled`, `stopped`) print from upstream's `print_log_entries`
that is not imported yet. Grams per filament come from, in order: the spool
usage rows recorded for that run (exact spool and price); the 3MF's per-slot
grams scaled to the grams really used; the total grams as one line.

## Routes

| Method and path | Purpose |
| --- | --- |
| `GET /rates`, `PUT /rates`, `GET /rates/history` | Rates |
| `GET /spool-prices`, `PUT/DELETE /spool-prices/{spool_id}` | Roll prices |
| `GET /prints` (`status`, `unallocated`, `expense`, dates), `POST /prints`, `POST /prints/import` | List, manual entry, import |
| `GET/PATCH/DELETE /prints/{id}`, `PUT /prints/{id}/allocations` | One print, plate split |
| `GET/POST /products`, `GET/PATCH/DELETE /products/{id}` | Catalogue with cost and price |
| `POST/GET/DELETE /products/{id}/photo` | Product photo (JPEG, max 1600 px) |
| `POST /quote` | Estimate from slicer grams, time and quantity |
| `GET/POST /system/deploy` | Fork deploy (see fork-install.md) |

Deleting a product with production history deactivates it instead.

## Screens

`/business` in the sidebar ("Negocio"), admin only, in Castilian Spanish with
English as the fallback for every other language. Tabs:

| Tab | Path | What it does |
| --- | --- | --- |
| Productos | `/business/products` | Catalogue with photo, cost per piece, price and margin; edit dialog with cost breakdown, extras and print history |
| Impresiones | `/business/prints` | Import from Bambuddy, manual entry, filters (all, unassigned, failed and cancelled), plate split by product |
| Calculadora | `/business/quote` | Quote from slicer grams, time, pieces per plate and quantity |
| Rollos | `/business/rolls` | Price paid per roll and roll weight, giving the €/kg of each spool |
| Tarifas | `/business/rates` | All rates; saving adds a version, with the earlier versions listed |

Amounts are typed with a comma or a dot and sent to the API as decimal
strings; the browser never does money arithmetic.
