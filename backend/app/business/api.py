"""HTTP routes of the business module, mounted under /api/v1/business.

Single-user module: every route needs an admin (or authentication off, as in
the rest of Bambuddy) or an API key an admin gave access to (see access.py).
Deploys and the keys' access itself are for admins only, and a deploy
additionally needs authentication on.

The MCP endpoint turns these routes into tools: a route's docstring is what an
assistant reads to choose one.
"""

import io
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.business import costing, deploy, schemas
from backend.app.business.access import MANAGE, READ, key_access, require_business
from backend.app.business.config import business_timezone
from backend.app.business.models import (
    BizAllocation,
    BizApiKeyAccess,
    BizChannel,
    BizExpense,
    BizPrint,
    BizProduct,
    BizProductExtra,
    BizQuote,
    BizSale,
    BizStockMovement,
)
from backend.app.business.money import ZERO, quantize_cents, quantize_unit, to_decimal
from backend.app.business.services import (
    dashboard as dashboard_service,
    expenses as expense_service,
    prints as print_service,
    sales as sales_service,
)
from backend.app.business.services.export import CsvStyle, to_csv
from backend.app.business.services.products import ProductCost, product_cost
from backend.app.business.services.rates import current_rate_set, to_rates, update_rates
from backend.app.core.auth import require_admin_if_auth_enabled
from backend.app.core.config import settings as app_settings
from backend.app.core.database import get_db
from backend.app.models.api_key import APIKey
from backend.app.models.user import User

router = APIRouter(prefix="/business", tags=["business"])

AdminUser = Annotated[User | None, Depends(require_admin_if_auth_enabled())]
Reader = Annotated[None, Depends(require_business(READ))]
Manager = Annotated[None, Depends(require_business(MANAGE))]
Db = Annotated[AsyncSession, Depends(get_db, scope="function")]

PHOTO_MAX_BYTES = 8 * 1024 * 1024
PHOTO_MAX_EDGE = 1600


def _naive_utc(value: datetime) -> datetime:
    """Stored datetimes are naive UTC, like upstream's."""
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _photo_dir() -> Path:
    return Path(app_settings.base_dir) / "business" / "products"


# --- Deploy -----------------------------------------------------------------------


class DeployRequest(BaseModel):
    ref: str = Field(default="main", description="Branch or tag of the fork to deploy")


@router.get("/system/deploy")
async def get_deploy_status(_user: AdminUser) -> dict[str, Any]:
    """State of the last fork deploy and any pending request."""
    return deploy.deploy_status()


@router.post("/system/deploy", status_code=202)
async def post_deploy(body: DeployRequest, user: AdminUser) -> dict[str, Any]:
    """Ask the host to deploy a branch or tag of the fork.

    Refused while authentication is off: a deploy restarts the service and must
    never be reachable anonymously.
    """
    # The admin dependency returns None only when authentication is disabled.
    if user is None:
        raise HTTPException(status_code=403, detail="Enable authentication to use the fork deploy endpoint.")
    try:
        request = deploy.request_deploy(body.ref, requested_by=user.username)
    except deploy.DeployError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"accepted": True, "request": request}


# --- API keys -----------------------------------------------------------------------


@router.get("/api-keys/access", response_model=list[schemas.ApiKeyAccessOut])
async def list_api_key_access(_user: AdminUser, db: Db):
    """The API keys with access to the module, and what each may do."""
    rows = await db.execute(
        select(BizApiKeyAccess)
        .join(APIKey, (APIKey.id == BizApiKeyAccess.api_key_ref) & (APIKey.key_prefix == BizApiKeyAccess.key_prefix))
        .order_by(BizApiKeyAccess.api_key_ref)
    )
    return [
        schemas.ApiKeyAccessOut(api_key_id=a.api_key_ref, can_read=a.can_read, can_manage=a.can_manage)
        for a in rows.scalars().all()
    ]


@router.put("/api-keys/{key_id}/access", response_model=schemas.ApiKeyAccessOut)
async def put_api_key_access(key_id: int, body: schemas.ApiKeyAccessIn, _user: AdminUser, db: Db):
    """Give an API key access to the module, or take it away. Applies at once."""
    api_key = await db.get(APIKey, key_id)
    if api_key is None:
        raise HTTPException(status_code=404, detail="API key not found")
    can_read = body.can_read or body.can_manage
    if can_read and api_key.user_id is not None:
        owner = await db.scalar(select(User).where(User.id == api_key.user_id).options(selectinload(User.groups)))
        if owner is None or not owner.is_admin:
            raise HTTPException(status_code=422, detail="The API key must belong to an administrator")
    access = await key_access(db, api_key)
    if access is None:
        # Also drops the row of a deleted key that had this id.
        await db.execute(delete(BizApiKeyAccess).where(BizApiKeyAccess.api_key_ref == key_id))
        access = BizApiKeyAccess(api_key_ref=key_id, key_prefix=api_key.key_prefix)
        db.add(access)
    access.can_read, access.can_manage = can_read, body.can_manage
    await db.flush()
    return schemas.ApiKeyAccessOut(api_key_id=key_id, can_read=can_read, can_manage=body.can_manage)


# --- Rates ------------------------------------------------------------------------


@router.get("/rates", response_model=schemas.RatesOut)
async def get_rates(_user: Reader, db: Db):
    """The rates that costs and prices are computed with."""
    return await current_rate_set(db)


@router.get("/rates/history", response_model=list[schemas.RatesOut])
async def get_rates_history(_user: Reader, db: Db):
    """Every version of the rates, newest first."""
    from backend.app.business.models import BizRateSet

    await current_rate_set(db)
    return (await db.execute(select(BizRateSet).order_by(BizRateSet.id.desc()))).scalars().all()


@router.put("/rates", response_model=schemas.RatesOut)
async def put_rates(body: schemas.RatesUpdate, _user: Manager, db: Db):
    """Save new rates. Past prints, quotes and sales keep the rates they used.

    The filament and electricity prices are Bambuddy settings, not set here.
    """
    try:
        return await update_rates(db, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- Spools -----------------------------------------------------------------------


@router.get("/spools", response_model=list[schemas.SpoolOut])
async def list_spools(_user: Reader, db: Db):
    """Inventory spools with the EUR/kg prints use. Prices are set in the inventory."""
    from backend.app.models.spool import Spool

    default = (await current_rate_set(db)).filament_eur_per_kg
    spools = (await db.execute(select(Spool).where(Spool.archived_at.is_(None)).order_by(Spool.id))).scalars().all()
    out = []
    for spool in spools:
        price = await print_service.spool_eur_per_kg(db, spool.id)
        out.append(
            schemas.SpoolOut(
                spool_id=spool.id,
                material=spool.material,
                color_name=spool.color_name,
                brand=spool.brand,
                eur_per_kg=default if price is None else price,
                is_default_price=price is None,
            )
        )
    return out


# --- Prints -----------------------------------------------------------------------


def _print_out(record: BizPrint) -> schemas.PrintOut:
    return schemas.PrintOut(
        id=record.id,
        source=record.source,
        print_log_entry_id=record.print_log_entry_id,
        name=record.name,
        status=record.status,
        is_expense=record.is_expense,
        started_at=record.started_at,
        duration_seconds=record.duration_seconds,
        total_grams=record.total_grams,
        energy_kwh=record.energy_kwh,
        energy_measured=record.energy_measured,
        filament_cost=record.filament_cost,
        energy_cost=record.energy_cost,
        machine_cost=record.machine_cost,
        total_cost=record.total_cost,
        rate_set_id=record.rate_set_id,
        has_thumbnail=bool(record.thumbnail_path and record.print_log_entry_id),
        notes=record.notes,
        filaments=[schemas.FilamentOut.model_validate(f) for f in record.filaments],
        allocations=[
            schemas.AllocationOut(
                product_id=a.product_id,
                product_name=a.product.name if a.product else "",
                good=a.good,
                rejected=a.rejected,
                grams_override=a.grams_override,
                grams=a.grams,
                cost_share=a.cost_share,
                unit_cost=a.unit_cost,
            )
            for a in record.allocations
        ],
        unallocated=record.unallocated,
        personal_grams=record.personal_grams,
        personal_cost=record.personal_cost,
    )


async def _get_print(db: AsyncSession, print_id: int) -> BizPrint:
    record = await db.get(BizPrint, print_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Print not found")
    return record


@router.get("/prints", response_model=list[schemas.PrintOut])
async def list_prints(
    _user: Reader,
    db: Db,
    status: Annotated[str | None, Query(pattern="^(completed|failed|cancelled)$")] = None,
    unallocated: bool = False,
    expense: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Finished, failed and cancelled prints with their cost and the products they were assigned to. One not assigned
    to a product is personal use and does not count for the business. ``unallocated`` lists those, failed ones too.
    """
    query = select(BizPrint).order_by(BizPrint.started_at.desc(), BizPrint.id.desc())
    if status:
        query = query.where(BizPrint.status == status)
    if expense:
        query = query.where(BizPrint.status != "completed")
    if date_from:
        query = query.where(BizPrint.started_at >= date_from)
    if date_to:
        query = query.where(BizPrint.started_at < date_to)
    if unallocated:
        query = query.where(~select(BizAllocation.id).where(BizAllocation.print_id == BizPrint.id).exists())
    records = (await db.execute(query.limit(limit).offset(offset))).scalars().all()
    return [_print_out(r) for r in records]


@router.post("/prints/import", response_model=schemas.ImportResult)
async def import_prints(_user: Manager, db: Db, since: datetime | None = None):
    """Copy finished, failed and cancelled prints recorded by Bambuddy, deleted ones included."""
    created = await print_service.import_new_prints(db, since=since)
    return schemas.ImportResult(imported=len(created), prints=[_print_out(r) for r in created])


@router.post("/prints/sync", response_model=schemas.SyncResult)
async def sync_prints(_user: Manager, db: Db):
    """Copy new prints. ``settling`` lists those that just ended: they are copied, with their cost, at ``ready_at``."""
    created = await print_service.import_new_prints(db, automatic=True)
    settling = [
        schemas.SettlingPrintOut(
            print_log_entry_id=e.id,
            name=print_service.entry_name(e),
            status=print_service.STATUS_MAP[e.status],
            started_at=e.started_at,
            duration_seconds=int(e.duration_seconds or 0),
            total_grams=to_decimal(e.filament_used_grams or 0),
            ready_at=(e.completed_at or e.started_at) + print_service.SETTLE_TIME,
        )
        for e in await print_service.settling_prints(db)
    ]
    return schemas.SyncResult(imported=len(created), settling=settling)


@router.post("/prints", response_model=schemas.PrintOut, status_code=201)
async def create_manual_print(body: schemas.ManualPrintIn, _user: Manager, db: Db):
    """Manual entry, for prints Bambuddy did not record."""
    try:
        record = await print_service.create_print(
            db,
            name=body.name,
            status=body.status,
            started_at=_naive_utc(body.started_at),
            duration_seconds=body.duration_minutes * 60,
            filaments=[
                print_service.FilamentLine(
                    grams=f.grams, material=f.material, color=f.color, spool_ref=f.spool_id, eur_per_kg=f.eur_per_kg
                )
                for f in body.filaments
            ],
            measured_kwh=body.energy_kwh,
            notes=body.notes,
        )
    except print_service.PrintError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await sales_service.sync_production(db, record)
    return _print_out(record)


@router.get("/prints/{print_id}", response_model=schemas.PrintOut)
async def get_print(print_id: int, _user: Reader, db: Db):
    """One print with its cost, filaments and the products it was assigned to."""
    return _print_out(await _get_print(db, print_id))


@router.patch("/prints/{print_id}", response_model=schemas.PrintOut)
async def update_print(print_id: int, body: schemas.PrintUpdate, _user: Manager, db: Db):
    """Change a print's name or notes."""
    record = await _get_print(db, print_id)
    for field in body.model_fields_set:
        setattr(record, field, getattr(body, field))
    await db.flush()
    return _print_out(record)


@router.delete("/prints/{print_id}", status_code=204)
async def delete_print(print_id: int, _user: Manager, db: Db):
    """Remove the module's copy. Bambuddy's own record is not touched; an
    imported print comes back only if imported by hand. Its production leaves the stock."""
    record = await _get_print(db, print_id)
    await sales_service.delete_print_movements(db, record.id)
    await print_service.delete_print(db, record)


@router.put("/prints/{print_id}/allocations", response_model=schemas.PrintOut)
async def put_allocations(
    print_id: int,
    body: list[schemas.AllocationIn],
    _user: Manager,
    db: Db,
    personal_grams: Annotated[Decimal, Query(ge=0)] = ZERO,
):
    """Assign a print to products, which makes it count for the business. An empty list makes it all personal use, and
    ``personal_grams`` only that part: its cost stays out of the products. A failed or cancelled print takes only
    rejected pieces. Mixed plates split by grams.
    """
    record = await _get_print(db, print_id)
    try:
        await print_service.set_allocations(
            db,
            record,
            [
                print_service.AllocationRequest(
                    product_id=a.product_id, good=a.good, rejected=a.rejected, grams_override=a.grams_override
                )
                for a in body
            ],
            personal=personal_grams,
        )
    except print_service.PrintError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await sales_service.sync_production(db, record)
    return _print_out(record)


# --- Products ---------------------------------------------------------------------


def _cost_out(cost: ProductCost) -> schemas.ProductCostOut:
    price = cost.price
    return schemas.ProductCostOut(
        batches=cost.batches,
        good_pieces=cost.good_pieces,
        rejected_pieces=cost.rejected_pieces,
        production_per_piece=cost.production_per_piece,
        extras_per_piece=cost.extras_per_piece,
        cost_per_piece=cost.cost_per_piece,
        multiplier=cost.multiplier,
        rounding_rule=cost.rounding_rule,
        price=(
            schemas.PriceOut(
                suggested=price.suggested,
                price=price.price,
                margin=price.margin,
                margin_pct=price.margin_pct,
                is_override=price.is_override,
            )
            if price
            else None
        ),
    )


async def _product_out(db: AsyncSession, product: BizProduct, rate_set=None) -> dict[str, Any]:
    return {
        "id": product.id,
        "name": product.name,
        "sku": product.sku,
        "description": product.description,
        "has_photo": bool(product.photo_path),
        "reference_grams": product.reference_grams,
        "multiplier": product.multiplier,
        "rounding_rule": product.rounding_rule,
        "manual_price": product.manual_price,
        "active": product.active,
        "extras": [schemas.ExtraOut.model_validate(e) for e in product.extras],
        "cost": _cost_out(await product_cost(db, product, rate_set)),
        "stock": await sales_service.stock_on_hand(db, product.id),
    }


async def _get_product(db: AsyncSession, product_id: int) -> BizProduct:
    product = await db.get(BizProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


async def _check_sku(db: AsyncSession, sku: str | None, product_id: int | None = None) -> None:
    if not sku:
        return
    query = select(BizProduct.id).where(BizProduct.sku == sku)
    if product_id is not None:
        query = query.where(BizProduct.id != product_id)
    if (await db.execute(query)).first():
        raise HTTPException(status_code=409, detail="Another product already uses this SKU")


@router.get("/products", response_model=list[schemas.ProductOut])
async def list_products(_user: Reader, db: Db, include_inactive: bool = False):
    """The product catalogue with cost per piece, price, margin and stock."""
    query = select(BizProduct).order_by(func.lower(BizProduct.name))
    if not include_inactive:
        query = query.where(BizProduct.active.is_(True))
    rate_set = await current_rate_set(db)
    return [await _product_out(db, p, rate_set) for p in (await db.execute(query)).scalars().all()]


@router.post("/products", response_model=schemas.ProductOut, status_code=201)
async def create_product(body: schemas.ProductIn, _user: Manager, db: Db):
    """Add a product to the catalogue."""
    await _check_sku(db, body.sku or None)
    data = body.model_dump(exclude={"extras"})
    data["sku"] = data["sku"] or None
    data["rounding_rule"] = body.rounding_rule.value if body.rounding_rule else None
    product = BizProduct(**data, extras=[BizProductExtra(name=e.name, unit_cost=e.unit_cost) for e in body.extras])
    db.add(product)
    await db.flush()
    return await _product_out(db, product)


@router.get("/products/{product_id}", response_model=schemas.ProductDetailOut)
async def get_product(product_id: int, _user: Reader, db: Db):
    """One product with its cost, price, stock and production history."""
    product = await _get_product(db, product_id)
    rows = (
        await db.execute(
            select(BizAllocation, BizPrint)
            .join(BizPrint, BizPrint.id == BizAllocation.print_id)
            .where(BizAllocation.product_id == product_id)
            .order_by(BizPrint.started_at.desc())
        )
    ).all()
    history = [
        schemas.ProductHistoryItem(
            print_id=p.id,
            print_name=p.name,
            started_at=p.started_at,
            good=a.good,
            rejected=a.rejected,
            cost_share=a.cost_share,
            unit_cost=a.unit_cost,
        )
        for a, p in rows
    ]
    return {**(await _product_out(db, product)), "history": history}


@router.patch("/products/{product_id}", response_model=schemas.ProductOut)
async def update_product(product_id: int, body: schemas.ProductUpdate, _user: Manager, db: Db):
    """Change a product. Only the fields sent change; null clears an optional one."""
    product = await _get_product(db, product_id)
    fields = body.model_fields_set
    if "name" in fields and body.name is None:
        raise HTTPException(status_code=422, detail="name cannot be empty")
    if "sku" in fields:
        await _check_sku(db, body.sku or None, product_id)
    for field in fields - {"extras"}:
        value = getattr(body, field)
        if field == "sku":
            value = value or None
        elif field == "rounding_rule" and value is not None:
            value = value.value
        elif field == "active" and value is None:
            continue
        setattr(product, field, value)
    if body.extras is not None:
        product.extras.clear()
        await db.flush()
        for extra in body.extras:
            product.extras.append(BizProductExtra(name=extra.name, unit_cost=extra.unit_cost))
    await db.flush()
    return await _product_out(db, product)


@router.delete("/products/{product_id}", status_code=204)
async def delete_product(product_id: int, _user: Manager, db: Db):
    """Delete a product with no production history; deactivate it otherwise."""
    product = await _get_product(db, product_id)
    used = (await db.execute(select(BizAllocation.id).where(BizAllocation.product_id == product_id).limit(1))).first()
    if used or await sales_service.product_in_use(db, product_id):
        product.active = False
        return
    if product.photo_path:
        (_photo_dir() / product.photo_path).unlink(missing_ok=True)
    await db.delete(product)


@router.post("/products/{product_id}/photo", response_model=schemas.ProductOut)
async def put_product_photo(product_id: int, _user: Manager, db: Db, file: Annotated[UploadFile, File()]):
    """Upload a photo. It is re-encoded as JPEG, at most 1600 px on its long edge."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    product = await _get_product(db, product_id)
    data = await file.read(PHOTO_MAX_BYTES + 1)
    if len(data) > PHOTO_MAX_BYTES:
        raise HTTPException(status_code=413, detail="The photo is larger than 8 MB")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE))
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=85)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=422, detail="The file is not a readable image") from exc
    directory = _photo_dir()
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{product.id}.jpg"
    (directory / name).write_bytes(out.getvalue())
    product.photo_path = name
    await db.flush()
    return await _product_out(db, product)


@router.get("/products/{product_id}/photo")
async def get_product_photo(product_id: int, _user: Reader, db: Db):
    product = await _get_product(db, product_id)
    path = _photo_dir() / (product.photo_path or "")
    if not product.photo_path or not path.is_file():
        raise HTTPException(status_code=404, detail="No photo")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.delete("/products/{product_id}/photo", status_code=204)
async def delete_product_photo(product_id: int, _user: Manager, db: Db):
    """Remove a product's photo."""
    product = await _get_product(db, product_id)
    if product.photo_path:
        (_photo_dir() / product.photo_path).unlink(missing_ok=True)
        product.photo_path = None


# --- Quote ------------------------------------------------------------------------


async def _quote(db: AsyncSession, body: schemas.QuoteIn) -> schemas.QuoteOut:
    rate_set = await current_rate_set(db)
    result = costing.quote(
        costing.QuoteInput(
            grams_per_plate=body.grams_per_plate,
            eur_per_kg=body.eur_per_kg,
            print_seconds_per_plate=int(body.print_minutes_per_plate * 60),
            pieces_per_plate=body.pieces_per_plate,
            quantity=body.quantity,
            extras_per_piece=body.extras_per_piece,
            multiplier=body.multiplier,
            rounding_rule=body.rounding_rule,
        ),
        to_rates(rate_set),
        await print_service.average_power_kw(db),
    )
    price = result.unit_price
    return schemas.QuoteOut(
        rate_set_id=rate_set.id,
        plates=result.plates,
        plate_filament=result.plate.filament,
        plate_energy=result.plate.energy,
        plate_machine=result.plate.machine,
        plate_total=result.plate.total,
        unit_cost=result.unit_cost,
        unit_price=schemas.PriceOut(
            suggested=price.suggested,
            price=price.price,
            margin=price.margin,
            margin_pct=price.margin_pct,
            is_override=price.is_override,
        ),
        total_cost=result.total_cost,
        total_price=result.total_price,
    )


@router.post("/quote", response_model=schemas.QuoteOut)
async def calculate_quote(body: schemas.QuoteIn, _user: Reader, db: Db):
    """Estimate cost and price from slicer numbers, before printing."""
    return await _quote(db, body)


def _saved_quote_out(q: BizQuote) -> schemas.SavedQuoteOut:
    return schemas.SavedQuoteOut(
        id=q.id,
        name=q.name,
        created_at=q.created_at,
        input=schemas.QuoteIn.model_validate_json(q.input_json),
        result=schemas.QuoteOut.model_validate_json(q.result_json),
        notes=q.notes,
    )


@router.get("/quotes", response_model=list[schemas.SavedQuoteOut])
async def list_quotes(_user: Reader, db: Db, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    """Saved quotes, newest first."""
    rows = (await db.execute(select(BizQuote).order_by(BizQuote.id.desc()).limit(limit))).scalars().all()
    return [_saved_quote_out(q) for q in rows]


@router.post("/quotes", response_model=schemas.SavedQuoteOut, status_code=201)
async def create_quote(body: schemas.SavedQuoteIn, _user: Manager, db: Db):
    """Compute and keep a quote. Its rates and results stay as they were."""
    result = await _quote(db, body.input)
    record = BizQuote(
        name=body.name,
        rate_set_id=result.rate_set_id,
        quantity=body.input.quantity,
        unit_cost=result.unit_cost,
        unit_price=result.unit_price.price,
        total_price=result.total_price,
        input_json=body.input.model_dump_json(),
        result_json=result.model_dump_json(),
        notes=body.notes,
    )
    db.add(record)
    await db.flush()
    await db.refresh(record)
    return _saved_quote_out(record)


@router.delete("/quotes/{quote_id}", status_code=204)
async def delete_quote(quote_id: int, _user: Manager, db: Db):
    """Delete a saved quote."""
    record = await db.get(BizQuote, quote_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Quote not found")
    await db.delete(record)


# --- Channels, sales and stock -----------------------------------------------------


@router.get("/channels", response_model=list[schemas.ChannelOut])
async def list_channels(_user: Reader, db: Db):
    """Sales channels and their fees."""
    await sales_service.default_channel(db)  # seeds "Venta física" on first use
    return (await db.execute(select(BizChannel).order_by(BizChannel.id))).scalars().all()


async def _check_channel_name(db: AsyncSession, name: str, channel_id: int | None = None) -> None:
    query = select(BizChannel.id).where(func.lower(BizChannel.name) == name.lower())
    if channel_id is not None:
        query = query.where(BizChannel.id != channel_id)
    if (await db.execute(query)).first():
        raise HTTPException(status_code=409, detail="Another channel already has this name")


@router.post("/channels", response_model=schemas.ChannelOut, status_code=201)
async def create_channel(body: schemas.ChannelIn, _user: Manager, db: Db):
    """Add a sales channel with its fees."""
    await _check_channel_name(db, body.name)
    channel = BizChannel(**body.model_dump())
    db.add(channel)
    await db.flush()
    return channel


@router.patch("/channels/{channel_id}", response_model=schemas.ChannelOut)
async def update_channel(channel_id: int, body: schemas.ChannelUpdate, _user: Manager, db: Db):
    """Fee changes apply to new sales only; recorded sales keep their fee."""
    channel = await db.get(BizChannel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "name" in changes:
        await _check_channel_name(db, changes["name"], channel_id)
    for key, value in changes.items():
        setattr(channel, key, value)
    await db.flush()
    return channel


def _sale_out(sale: BizSale) -> schemas.SaleOut:
    margin = None
    if sale.profit is not None and sale.revenue:
        margin = (sale.profit / sale.revenue * 100).quantize(Decimal("0.1"))
    return schemas.SaleOut(
        id=sale.id,
        product_id=sale.product_id,
        product_name=sale.product.name,
        channel_id=sale.channel_id,
        channel_name=sale.channel.name,
        sold_at=sale.sold_at,
        quantity=sale.quantity,
        unit_price=sale.unit_price,
        unit_cost=sale.unit_cost,
        revenue=sale.revenue,
        cost=sale.cost,
        fee=sale.fee,
        profit=sale.profit,
        margin_pct=margin,
        rate_set_id=sale.rate_set_id,
        notes=sale.notes,
    )


@router.get("/sales", response_model=list[schemas.SaleOut])
async def list_sales(
    _user: Reader,
    db: Db,
    product_id: int | None = None,
    channel_id: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Sales, newest first, with revenue, cost, fee and profit."""
    query = select(BizSale).order_by(BizSale.sold_at.desc(), BizSale.id.desc())
    if product_id is not None:
        query = query.where(BizSale.product_id == product_id)
    if channel_id is not None:
        query = query.where(BizSale.channel_id == channel_id)
    if date_from:
        query = query.where(BizSale.sold_at >= date_from)
    if date_to:
        query = query.where(BizSale.sold_at < date_to)
    rows = (await db.execute(query.limit(limit).offset(offset))).scalars().all()
    return [_sale_out(s) for s in rows]


@router.post("/sales", response_model=schemas.SaleOut, status_code=201)
async def create_sale(body: schemas.SaleIn, _user: Manager, db: Db):
    """Record a sale. Price defaults to the product's price; its cost is frozen."""
    try:
        sale = await sales_service.create_sale(
            db,
            sales_service.SaleRequest(
                product_id=body.product_id,
                quantity=body.quantity,
                sold_at=_naive_utc(body.sold_at),
                channel_id=body.channel_id,
                unit_price=body.unit_price,
                notes=body.notes,
            ),
        )
    except sales_service.SaleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _sale_out(sale)


@router.delete("/sales/{sale_id}", status_code=204)
async def delete_sale(sale_id: int, _user: Manager, db: Db):
    """Remove a sale recorded by mistake; its pieces go back to stock."""
    sale = await db.get(BizSale, sale_id)
    if sale is None:
        raise HTTPException(status_code=404, detail="Sale not found")
    await sales_service.delete_sale(db, sale)


# --- Expenses ---------------------------------------------------------------------


async def _get_expense(db: AsyncSession, expense_id: int) -> BizExpense:
    expense = await db.get(BizExpense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    return expense


@router.get("/expenses", response_model=list[schemas.ExpenseOut])
async def list_expenses(
    _user: Reader, db: Db, excluded: bool = False, limit: Annotated[int, Query(ge=1, le=1000)] = 200
):
    """What the business paid for, newest first, with its category and shop. Priced spools of the inventory are
    included by themselves. ``excluded`` lists instead the spools left out because the business did not buy them.
    """
    return await expense_service.list_expenses(db, excluded=excluded, limit=limit)


@router.post("/expenses", response_model=schemas.ExpenseOut, status_code=201)
async def create_expense(body: schemas.ExpenseIn, _user: Manager, db: Db):
    """Record a cost of the business (spare part, tool...). It does not change the cost of any piece.
    Not for spools: enter their price in the inventory and they appear here.
    """
    expense = BizExpense(**body.model_dump())
    db.add(expense)
    await db.flush()
    return expense


@router.patch("/expenses/{expense_id}", response_model=schemas.ExpenseOut)
async def update_expense(expense_id: int, body: schemas.ExpenseUpdate, _user: Manager, db: Db):
    """Correct a recorded cost. A spool's price, name and shop are changed in the inventory."""
    expense = await _get_expense(db, expense_id)
    changes = body.model_dump(exclude_unset=True)
    if expense.spool_ref is not None and changes.keys() - {"spent_on", "notes"}:
        raise HTTPException(status_code=422, detail="Change the spool's price, name or shop in the inventory.")
    for field, value in changes.items():
        setattr(expense, field, value)
    await db.flush()
    return expense


@router.delete("/expenses/{expense_id}", status_code=204)
async def delete_expense(expense_id: int, _user: Manager, db: Db):
    """Remove a cost. A spool stays in the inventory, left out of the costs."""
    await expense_service.delete_expense(db, await _get_expense(db, expense_id))


@router.post("/expenses/{expense_id}/restore", status_code=204)
async def restore_expense(expense_id: int, _user: Manager, db: Db):
    """Count again a spool that was left out of the costs. Without a price, it counts once it has one."""
    (await _get_expense(db, expense_id)).hidden = False
    await db.flush()
    await expense_service.sync_spools(db)


# --- Stock ------------------------------------------------------------------------


@router.get("/stock", response_model=list[schemas.StockOut])
async def list_stock(_user: Reader, db: Db, include_inactive: bool = False):
    """Stock per product, with its value at the current cost per piece."""
    levels = await sales_service.stock_levels(db)
    query = select(BizProduct).order_by(func.lower(BizProduct.name))
    if not include_inactive:
        query = query.where(BizProduct.active.is_(True))
    rate_set = await current_rate_set(db)
    out = []
    for product in (await db.execute(query)).scalars().all():
        line = levels.get(product.id) or sales_service.StockLine(product.id, 0, 0, 0)
        unit_cost = (await product_cost(db, product, rate_set)).cost_per_piece
        value = quantize_unit(unit_cost * line.on_hand) if unit_cost is not None and line.on_hand > 0 else None
        out.append(
            schemas.StockOut(
                product_id=product.id,
                product_name=product.name,
                sku=product.sku,
                active=product.active,
                produced=line.produced,
                sold=line.sold,
                adjusted=line.adjusted,
                on_hand=line.on_hand,
                unit_cost=unit_cost,
                value=value,
            )
        )
    return out


@router.get("/stock/movements", response_model=list[schemas.MovementOut])
async def list_movements(
    _user: Reader, db: Db, product_id: int | None = None, limit: Annotated[int, Query(ge=1, le=1000)] = 200
):
    """Stock movements, newest first: production, sales and adjustments made by hand."""
    query = select(BizStockMovement).order_by(BizStockMovement.occurred_at.desc(), BizStockMovement.id.desc())
    if product_id is not None:
        query = query.where(BizStockMovement.product_id == product_id)
    return (await db.execute(query.limit(limit))).scalars().all()


@router.post("/stock/adjustments", response_model=schemas.MovementOut, status_code=201)
async def create_adjustment(body: schemas.AdjustmentIn, _user: Manager, db: Db):
    """Correct the stock by hand: + pieces found, - pieces lost, broken or given away."""
    if body.quantity == 0:
        raise HTTPException(status_code=422, detail="The adjustment cannot be zero.")
    await _get_product(db, body.product_id)
    when = body.occurred_at or datetime.now(UTC)
    movement = BizStockMovement(
        product_id=body.product_id,
        kind="adjustment",
        quantity=body.quantity,
        occurred_at=_naive_utc(when),
        notes=body.notes,
    )
    db.add(movement)
    await db.flush()
    return movement


@router.delete("/stock/adjustments/{movement_id}", status_code=204)
async def delete_adjustment(movement_id: int, _user: Manager, db: Db):
    """Remove a stock adjustment made by hand."""
    movement = await db.get(BizStockMovement, movement_id)
    if movement is None or movement.kind != "adjustment":
        raise HTTPException(status_code=404, detail="Adjustment not found")
    await db.delete(movement)


# --- Dashboard and CSV export ------------------------------------------------------

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
Month = Annotated[str | None, Query(pattern=MONTH_PATTERN)]


def _period(first: str | None, last: str | None) -> tuple[str, str]:
    """Defaults to the last 12 months; at most 10 years."""
    if first is None or last is None:
        default_first, default_last = dashboard_service.last_months(12)
        first, last = first or default_first, last or default_last
    if first > last:
        raise HTTPException(status_code=422, detail="The first month is after the last one.")
    if len(dashboard_service.month_range(date.fromisoformat(f"{first}-01"), date.fromisoformat(f"{last}-01"))) > 120:
        raise HTTPException(status_code=422, detail="The period can be 10 years at most.")
    return first, last


def _month_out(fig: dashboard_service.MonthFigures) -> schemas.MonthOut:
    return schemas.MonthOut(
        month=fig.month,
        prints=fig.prints,
        failed_prints=fig.failed_prints,
        failure_rate=fig.failure_rate,
        filament_grams=fig.filament_grams,
        failed_grams=fig.failed_grams,
        personal_grams=fig.personal_grams,
        personal_cost=fig.personal_cost,
        production_cost=fig.production_cost,
        failure_expense=fig.failure_expense,
        purchases=fig.purchases,
        pieces_good=fig.pieces_good,
        pieces_rejected=fig.pieces_rejected,
        units_sold=fig.units_sold,
        revenue=fig.revenue,
        fees=fig.fees,
        cost_of_sales=fig.cost_of_sales,
        gross_profit=fig.gross_profit,
        net_profit=fig.net_profit,
    )


@router.get("/dashboard", response_model=schemas.DashboardOut)
async def get_dashboard(_user: Reader, db: Db, first: Month = None, last: Month = None, top: int = 5):
    """Monthly figures of the business and top products. ``net_profit`` is the balance: sales minus fees and costs paid
    (``purchases``). ``personal_grams`` and ``personal_cost`` are the prints not assigned to a product, in no other figure.
    """
    first, last = _period(first, last)
    tz = business_timezone()
    board = await dashboard_service.build_dashboard(db, first, last, tz, top=max(1, min(top, 50)))
    return schemas.DashboardOut(
        first=first,
        last=last,
        timezone=tz.key,
        months=[_month_out(m) for m in board.months],
        totals=_month_out(board.totals),
        top_products=[
            schemas.TopProductOut(
                product_id=p.product_id,
                name=p.name,
                units_sold=p.units_sold,
                revenue=p.revenue,
                profit=p.profit,
                pieces_good=p.pieces_good,
            )
            for p in board.top_products
        ],
    )


EXPORTS = ("monthly", "prints", "sales", "expenses", "products", "stock")


@router.get("/export/{dataset}.csv")
async def export_csv(
    dataset: str,
    _user: Reader,
    db: Db,
    first: Month = None,
    last: Month = None,
    style: CsvStyle = CsvStyle.EXCEL,
):
    """Download data as CSV. monthly, prints, sales and expenses take the period;
    products and stock are as of now."""
    if dataset not in EXPORTS:
        raise HTTPException(status_code=404, detail="Unknown export")
    tz = business_timezone()
    first, last = _period(first, last)
    start, end = dashboard_service.utc_bounds(first, last, tz)
    header: list[str]
    rows: list[list[object]]
    if dataset == "monthly":
        board = await dashboard_service.build_dashboard(db, first, last, tz)
        header = list(schemas.MonthOut.model_fields)
        rows = [[getattr(_month_out(m), h) for h in header] for m in [*board.months, board.totals]]
    elif dataset == "prints":
        header = [
            "id", "started_at", "name", "status", "source", "duration_minutes", "grams", "energy_kwh",
            "filament_cost", "energy_cost", "machine_cost", "total_cost", "general_expense", "personal_grams", "products", "rate_set_id",
        ]  # fmt: skip
        records = (
            (
                await db.execute(
                    select(BizPrint)
                    .where(BizPrint.started_at >= start, BizPrint.started_at < end)
                    .order_by(BizPrint.started_at, BizPrint.id)
                )
            )
            .scalars()
            .all()
        )
        rows = [
            [
                r.id,
                r.started_at,
                r.name,
                r.status,
                r.source,
                round(r.duration_seconds / 60),
                r.total_grams,
                r.energy_kwh,
                r.filament_cost,
                r.energy_cost,
                r.machine_cost,
                r.total_cost,
                r.is_expense,
                r.personal_grams,
                " | ".join(f"{a.product.name} ({a.good}+{a.rejected})" for a in r.allocations),
                r.rate_set_id,
            ]  # fmt: skip
            for r in records
        ]
    elif dataset == "sales":
        header = [
            "id", "sold_at", "product", "sku", "channel", "quantity", "unit_price", "unit_cost", "revenue",
            "fee", "cost", "profit", "notes",
        ]  # fmt: skip
        sales = (
            (
                await db.execute(
                    select(BizSale).where(BizSale.sold_at >= start, BizSale.sold_at < end).order_by(BizSale.sold_at)
                )
            )
            .scalars()
            .all()
        )
        rows = [
            [
                s.id,
                s.sold_at,
                s.product.name,
                s.product.sku,
                s.channel.name,
                s.quantity,
                s.unit_price,
                s.unit_cost,
                quantize_cents(s.revenue),
                quantize_cents(s.fee),
                s.cost,
                None if s.profit is None else quantize_cents(s.profit),
                s.notes,
            ]  # fmt: skip
            for s in sales
        ]
    elif dataset == "expenses":
        header = ["id", "spent_on", "category", "name", "shop", "amount", "notes"]
        expenses = await expense_service.list_expenses(db, *expense_service.period(first, last))
        rows = [
            [e.id, e.spent_on.isoformat(), e.category, e.name, e.shop, quantize_cents(e.amount), e.notes]
            for e in reversed(expenses)
        ]
    else:
        levels = await sales_service.stock_levels(db)
        rate_set = await current_rate_set(db)
        products = (await db.execute(select(BizProduct).order_by(func.lower(BizProduct.name)))).scalars().all()
        if dataset == "products":
            header = [
                "id", "name", "sku", "active", "reference_grams", "extras_per_piece",
                "cost_per_piece", "multiplier", "rounding_rule", "manual_price", "price", "margin", "margin_pct", "stock",
            ]  # fmt: skip
            rows = []
            for p in products:
                cost = await product_cost(db, p, rate_set)
                price = cost.price
                line = levels.get(p.id)
                rows.append(
                    [
                        p.id,
                        p.name,
                        p.sku,
                        p.active,
                        p.reference_grams,
                        cost.extras_per_piece,
                        cost.cost_per_piece,
                        cost.multiplier,
                        cost.rounding_rule.value,
                        p.manual_price,
                        price.price if price else None,
                        price.margin if price else None,
                        price.margin_pct if price else None,
                        line.on_hand if line else 0,
                    ]  # fmt: skip
                )
        else:
            header = ["product_id", "name", "sku", "produced", "sold", "adjusted", "on_hand", "unit_cost", "value"]
            rows = []
            for p in products:
                line = levels.get(p.id) or sales_service.StockLine(p.id, 0, 0, 0)
                unit = (await product_cost(db, p, rate_set)).cost_per_piece
                value = quantize_unit(unit * line.on_hand) if unit is not None and line.on_hand > 0 else None
                rows.append([p.id, p.name, p.sku, line.produced, line.sold, line.adjusted, line.on_hand, unit, value])
    body = to_csv(header, rows, style, tz)
    suffix = "" if dataset in ("products", "stock") else f"-{first}-{last}"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="bambuddy-{dataset}{suffix}.csv"'},
    )


# --- Route names -------------------------------------------------------------------

# "list_sales" -> "list_business_sales". A route's name is the name of its MCP
# tool, read among those of the rest of Bambuddy (which has prints and stock
# of its own). The verb stays first: the endpoint reads from it what a tool does.
for _route in router.routes:
    if isinstance(_route, APIRoute):
        _verb, _, _rest = _route.name.partition("_")
        _route.name = f"{_verb}_business_{_rest}"
