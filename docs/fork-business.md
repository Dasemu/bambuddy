# Business module

Costs, prices and production history for 3D-printed figurines, on top of the
prints Bambuddy already records. Backend: `backend/app/business/`. All routes
are under `/api/v1/business` and need an admin (or authentication off), or an
API key with access (see [API keys and MCP](#api-keys-and-mcp)).

## How a cost is built

1. **Print (plate) cost** = filament + electricity + printer wear.
   - Filament: grams × EUR/kg per filament. EUR/kg is the inventory
     spool's `cost_per_kg`, else the default filament price of the settings.
   - Electricity: the cost Bambuddy recorded for the print, else the smart
     plug's measured kWh, else an estimate, × EUR/kWh. The estimate is the
     printer's average power over the prints its plug did measure × hours
     (manual prints and quotes: the average of all printers), or 0.12 kW ×
     hours when nothing was ever measured. A price of 0 is a real price.
   - Printer wear: the wear cost Bambuddy recorded for the print, from the
     printer's own hourly rate. A printer without one has no wear cost, and
     neither do manual prints and quotes.
2. **Failed and cancelled prints** are a general expense of the month. They
   do not raise any piece cost. **A print not assigned to a product is the
   owners' own use**, whatever its result: it counts in no figure of the
   business, though its spool is still a cost in full, as that was paid. So a
   failed print is an expense only once it is assigned, with rejected pieces
   and no good ones. Of an assigned print, a part in grams can be left
   as personal use: its cost, in proportion, is not charged to the products.
3. **Plate split**: a print is assigned to one or more products
   with good and rejected pieces. Each product's share follows its grams:
   pieces (good + rejected) × the product's reference grams per piece, or a
   grams value edited by hand. Shares always add up exactly to the print cost
   less its personal part.
4. **Cost per good piece** = share ÷ good pieces (rejected pieces make the good
   ones dearer) + extras per piece.
   A product's cost is the weighted average of its last N production runs
   (N = `cost_window`, default 5).
5. **Price** = cost × multiplier (global, or per product), rounded up by the
   rounding rule (`none`, `up_0_50`, `up_1`, `end_90`, `end_95`), unless a
   manual price is set. Margin = price − cost, and margin ÷ price in %.

All amounts are `Decimal`, stored as integers of 1/10,000 EUR (`Money`
type), and sent as strings in JSON (`"12.50"`). Inputs accept `"12,5"`.

## Two separate accounts

- **Production cost**: what making one piece takes (above). It sets the price
  and the margin of each piece.
- **Costs** (`biz_expense`): what the business paid. The balance of a month is
  revenue − fees − costs paid. Production cost is not subtracted from it: that
  filament was already counted when the spool was bought.

Spools are not typed in Costes. Every spool of the inventory with a price is a
cost of `cost_per_kg` × its net weight, on the day it was added (the day can be
changed). It follows the inventory's price and purchase source, and stays when
the spool is deleted. A spool the business did not buy can be left out. Schema
step 3 leaves out the spools that had no price when it ran.

## One place per price

| Price | Set in | In the module |
| --- | --- | --- |
| €/kg of a spool | Filamento → spool → Color y coste (per kg, or the price of the whole roll) | Read only |
| Default €/kg, €/kWh | Ajustes → cost tracking | Shown in Tarifas, read only |
| Price of a whole spool as a cost | Filamento → spool | Appears in Costes by itself |
| Wear €/h of a printer | Impresoras → edit printer | Part of the prints Bambuddy records |
| Multiplier, rounding | Tarifas | |

Schema step 2 moved the prices entered in the module before this to Bambuddy:
roll prices to the spool's `cost_per_kg`, and default prices edited in Tarifas
to the settings. The module's value replaced Bambuddy's (logged as `Fork: ...`)
because past costs were computed with it.

## Rates

Rates are versioned rows of `biz_rate_set`; saving creates a new row. Every
print stores the `rate_set_id` and the amounts it was computed with, so later
changes never alter past records. The filament and electricity prices are
copies of the upstream settings `default_filament_cost` and
`energy_cost_per_kwh`: a change there adds a version the next time the rates
are read. `PUT /rates` refuses both.

Labour, a general wear rate and the printer power were rates once. No cost uses
them now; their columns (`biz_rate_set`, `biz_product.labour_minutes`) stay as a
record, and prints, sales and quotes saved with them keep their amounts.

## Tables

| Table | Holds |
| --- | --- |
| `biz_schema_version` | Fork schema version (see `migrations.py`) |
| `biz_rate_set` | Versioned rates |
| `biz_spool_price` | Retired: roll prices entered before schema step 2 |
| `biz_skipped_print` | Bambuddy prints deleted from the module, left out of the automatic copy |
| `biz_print`, `biz_print_filament` | Prints with frozen costs, grams per filament |
| `biz_product`, `biz_product_extra` | Catalogue, per-piece extras |
| `biz_allocation` | Plate split: product, good, rejected, grams, cost share |
| `biz_channel` | Sales channels: name, fee percentage, fixed fee per sale |
| `biz_sale` | Sales with frozen price, cost, fee and profit |
| `biz_expense` | Costs paid by the business: name, type, amount, day, shop; spools linked by `spool_ref` |
| `biz_stock_movement` | Production, sale and adjustment movements (stock = sum) |
| `biz_quote` | Saved quotes: inputs and results as JSON, rate set |
| `biz_api_key_access` | Access of an upstream API key to the module: read, manage |

Upstream rows are referenced by plain ids (`print_log_entry_id`,
`upstream_archive_ref`, `spool_id`, `spool_ref`), never by foreign keys.

## Importing prints

`POST /prints/import` copies every finished (`completed`), `failed` and
cancelled (`cancelled`, `stopped`) print from upstream's `print_log_entries`
that is not imported yet, deleted ones included. While the module is on screen it calls
`POST /prints/sync` every minute, which does the same but leaves out prints
deleted from the module and those that ended less than 15 minutes ago (their
energy may still be being recorded). It returns the latter in `settling`, and
Impresiones shows them as "Pendiente de cerrar coste" until they are copied. Grams per filament come from, in order: the spool
usage rows recorded for that run (exact spool and price); the 3MF's per-slot
grams scaled to the grams really used; the total grams as one line.

## Routes

| Method and path | Purpose |
| --- | --- |
| `GET /rates`, `PUT /rates`, `GET /rates/history` | Rates |
| `GET /spools` | Inventory spools with the €/kg prints use |
| `GET /prints` (`status`, `unallocated`, `expense`, dates), `POST /prints`, `POST /prints/import`, `POST /prints/sync` | List, manual entry, import |
| `GET/PATCH/DELETE /prints/{id}`, `PUT /prints/{id}/allocations` (`personal_grams`) | One print, plate split |
| `GET/POST /products`, `GET/PATCH/DELETE /products/{id}` | Catalogue with cost and price |
| `POST/GET/DELETE /products/{id}/photo` | Product photo (JPEG, max 1600 px) |
| `POST /quote` | Estimate from slicer grams, time and quantity |
| `GET/POST /quotes`, `DELETE /quotes/{id}` | Saved quotes, with rates and results frozen |
| `GET/POST /channels`, `PATCH /channels/{id}` | Sales channels and their fees |
| `GET/POST /sales`, `DELETE /sales/{id}` | Sales; price, cost and fee frozen when recorded |
| `GET/POST /expenses`, `PATCH/DELETE /expenses/{id}`, `POST /expenses/{id}/restore` | Costs paid; `GET` with `excluded=true` lists the spools left out |
| `GET /dashboard?first=YYYY-MM&last=YYYY-MM` | Monthly figures and top products (default: last 12 months) |
| `GET /export/{monthly,prints,sales,expenses,products,stock}.csv` | CSV export; `style=excel` (default) or `standard` |
| `GET /stock`, `GET /stock/movements`, `POST /stock/adjustments`, `DELETE /stock/adjustments/{id}` | Stock per product and its movements |
| `GET /api-keys/access`, `PUT /api-keys/{id}/access` | What each API key may do here (admin only) |
| `GET/POST /system/deploy` | Fork deploy (see fork-install.md) |

Deleting a product with production history deactivates it instead.

## API keys and MCP

An API key has no access to the module until an administrator gives it, in
Settings > API Keys, when creating the key or later with the pencil:

- **View the business** (`can_read`): every `GET`, and computing a quote.
- **Manage the business** (`can_manage`, includes viewing): everything else.

Deploys and the access itself are never open to a key. A key whose owner is no
longer an administrator loses its access. Checked in `access.py`; changes apply
to the next request.

Bambuddy's MCP endpoint (`/mcp`) lists the module's routes as tools for the
keys that may use them, named `list_business_sales`, `get_business_dashboard`
and so on. A new route becomes a tool by itself: give it `Reader` or `Manager`
in `api.py` and a docstring. Photo uploads and CSV exports are left out, as the
endpoint does with every file.

## Screens

`/business` in the sidebar ("Negocio"), admin only, in Castilian Spanish with
English as the fallback for every other language. Tabs:

| Tab | Path | What it does |
| --- | --- | --- |
| Panel | `/business/dashboard` | Monthly revenue, costs, balance, filament, failure rate, top products, CSV export (opens first) |
| Productos | `/business/products` | Catalogue with photo, cost per piece, price and margin; edit dialog with cost breakdown, extras and print history |
| Impresiones | `/business/prints` | Import from Bambuddy, manual entry, filters (all, unassigned, failed and cancelled), plate split by product |
| Ventas | `/business/sales` | Record a sale (price defaults to the product's price), with cost, fee and profit |
| Costes | `/business/expenses` | What the business paid for: spools (from the inventory), spare parts, tools... |
| Stock | `/business/stock` | Pieces on hand per product, value at cost, movements and manual adjustments |
| Calculadora | `/business/quote` | Quote from slicer grams, time, pieces per plate and quantity; save, reload and delete quotes |
| Tarifas | `/business/rates` | The module's rates, and Bambuddy's prices to read; saving adds a version, with the earlier versions listed. Sales channels and their fees |

Amounts are typed with a comma or a dot and sent to the API as decimal
strings; the browser never does money arithmetic.

## Sales and stock

- A sale stores its unit price, the product's cost per piece at that moment,
  the channel fee and the profit. Later changes to rates, costs or fees do not
  touch it. Revenue and fee are rounded to the cent (half up); profit is
  revenue − fee − cost. With no production yet the cost is unknown and the
  sale needs an explicit price.
- Channel fee = revenue × percentage / 100 + fixed amount per sale. The
  default channel, "Venta física", has no fee.
- Stock on hand is the sum of `biz_stock_movement`: production rows mirror the
  good pieces of each print's split (rewritten when the split changes, removed
  with the print), sale rows subtract, adjustments are entered by hand. Stock
  can go negative (a sale of pieces made before the module was in use); an
  adjustment fixes it.
- A product with sales or stock movements is deactivated instead of deleted.

## Dashboard and export

Months follow the business time zone: `FORK_TIMEZONE`, else `TZ`, else
Europe/Madrid (stored times are UTC). Per month:

- prints, filament and every figure below but the last: only prints assigned
  to a product;
- production cost: total cost of completed prints;
- failure expense: total cost of failed and cancelled prints;
- revenue, fees and cost of sales: from the sales of the month, with the cost
  frozen on each sale (a sale with unknown cost adds none);
- gross profit = revenue − fees − cost of sales; net profit (the balance) =
  revenue − fees − costs paid;
- failure rate = failed and cancelled prints / all prints;
- personal use: grams and cost of the prints not assigned to a product, and the part
  left out of the assigned ones.

Top products rank by revenue, then pieces sold and produced; their profit
counts only sales whose cost was known.

CSV `excel` style: semicolons, decimal comma, UTF-8 with BOM, local times
(opens directly in a Spanish Excel or LibreOffice). `standard`: commas,
decimal point, no BOM.
