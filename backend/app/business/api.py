"""HTTP routes of the business module, mounted under /api/v1/business.

Single-user module: every route needs an admin (or authentication off, as in
the rest of Bambuddy). The deploy endpoint additionally needs authentication on.
"""

import io
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business import costing, deploy, schemas
from backend.app.business.models import BizAllocation, BizPrint, BizProduct, BizProductExtra, BizSpoolPrice
from backend.app.business.money import quantize_unit, to_decimal
from backend.app.business.services import prints as print_service
from backend.app.business.services.products import ProductCost, product_cost
from backend.app.business.services.rates import current_rate_set, to_rates, update_rates
from backend.app.core.auth import require_admin_if_auth_enabled
from backend.app.core.config import settings as app_settings
from backend.app.core.database import get_db
from backend.app.models.user import User

router = APIRouter(prefix="/business", tags=["business"])

AdminUser = Annotated[User | None, Depends(require_admin_if_auth_enabled())]
Db = Annotated[AsyncSession, Depends(get_db, scope="function")]

PHOTO_MAX_BYTES = 8 * 1024 * 1024
PHOTO_MAX_EDGE = 1600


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


# --- Rates ------------------------------------------------------------------------


@router.get("/rates", response_model=schemas.RatesOut)
async def get_rates(_user: AdminUser, db: Db):
    return await current_rate_set(db)


@router.get("/rates/history", response_model=list[schemas.RatesOut])
async def get_rates_history(_user: AdminUser, db: Db):
    from backend.app.business.models import BizRateSet

    await current_rate_set(db)
    return (await db.execute(select(BizRateSet).order_by(BizRateSet.id.desc()))).scalars().all()


@router.put("/rates", response_model=schemas.RatesOut)
async def put_rates(body: schemas.RatesUpdate, _user: AdminUser, db: Db):
    """Save new rates. Past prints, quotes and sales keep the rates they used."""
    try:
        return await update_rates(db, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- Spool prices -----------------------------------------------------------------


async def _spool_price_out(db: AsyncSession, spool, price: BizSpoolPrice | None, default: Decimal):
    if price is not None and price.roll_grams > 0:
        eur_per_kg, source = quantize_unit(price.roll_price / price.roll_grams * 1000), "roll_price"
    elif spool.cost_per_kg:
        eur_per_kg, source = quantize_unit(to_decimal(spool.cost_per_kg)), "upstream"
    else:
        eur_per_kg, source = default, "default"
    return schemas.SpoolPriceOut(
        spool_id=spool.id,
        material=spool.material,
        color_name=spool.color_name,
        brand=spool.brand,
        label_weight=spool.label_weight,
        archived=spool.archived_at is not None,
        roll_price=price.roll_price if price else None,
        roll_grams=price.roll_grams if price else None,
        eur_per_kg=eur_per_kg,
        source=source,
    )


@router.get("/spool-prices", response_model=list[schemas.SpoolPriceOut])
async def list_spool_prices(_user: AdminUser, db: Db, include_archived: bool = False):
    from backend.app.models.spool import Spool

    rates = to_rates(await current_rate_set(db))
    query = select(Spool).order_by(Spool.id)
    if not include_archived:
        query = query.where(Spool.archived_at.is_(None))
    spools = (await db.execute(query)).scalars().all()
    prices = {p.spool_id: p for p in (await db.execute(select(BizSpoolPrice))).scalars().all()}
    return [await _spool_price_out(db, s, prices.get(s.id), rates.filament_eur_per_kg) for s in spools]


@router.put("/spool-prices/{spool_id}", response_model=schemas.SpoolPriceOut)
async def put_spool_price(spool_id: int, body: schemas.SpoolPriceIn, _user: AdminUser, db: Db):
    """Set what a roll cost in total. EUR/kg is derived from the roll's weight."""
    from backend.app.models.spool import Spool

    spool = await db.get(Spool, spool_id)
    if spool is None:
        raise HTTPException(status_code=404, detail="Spool not found")
    grams = body.roll_grams or spool.label_weight
    if not grams or grams <= 0:
        raise HTTPException(status_code=422, detail="The roll weight must be positive")
    price = (await db.execute(select(BizSpoolPrice).where(BizSpoolPrice.spool_id == spool_id))).scalar_one_or_none()
    if price is None:
        price = BizSpoolPrice(spool_id=spool_id, roll_price=body.roll_price, roll_grams=grams)
        db.add(price)
    else:
        price.roll_price, price.roll_grams = body.roll_price, grams
    await db.flush()
    rates = to_rates(await current_rate_set(db))
    return await _spool_price_out(db, spool, price, rates.filament_eur_per_kg)


@router.delete("/spool-prices/{spool_id}", status_code=204)
async def delete_spool_price(spool_id: int, _user: AdminUser, db: Db):
    price = (await db.execute(select(BizSpoolPrice).where(BizSpoolPrice.spool_id == spool_id))).scalar_one_or_none()
    if price is not None:
        await db.delete(price)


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
        unallocated=not record.is_expense and not record.allocations,
    )


async def _get_print(db: AsyncSession, print_id: int) -> BizPrint:
    record = await db.get(BizPrint, print_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Print not found")
    return record


@router.get("/prints", response_model=list[schemas.PrintOut])
async def list_prints(
    _user: AdminUser,
    db: Db,
    status: Annotated[str | None, Query(pattern="^(completed|failed|cancelled)$")] = None,
    unallocated: bool = False,
    expense: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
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
        query = query.where(BizPrint.status == "completed").where(
            ~select(BizAllocation.id).where(BizAllocation.print_id == BizPrint.id).exists()
        )
    records = (await db.execute(query.limit(limit).offset(offset))).scalars().all()
    return [_print_out(r) for r in records]


@router.post("/prints/import", response_model=schemas.ImportResult)
async def import_prints(_user: AdminUser, db: Db, since: datetime | None = None):
    """Copy finished, failed and cancelled prints recorded by Bambuddy."""
    created = await print_service.import_new_prints(db, since=since)
    return schemas.ImportResult(imported=len(created), prints=[_print_out(r) for r in created])


@router.post("/prints", response_model=schemas.PrintOut, status_code=201)
async def create_manual_print(body: schemas.ManualPrintIn, _user: AdminUser, db: Db):
    """Manual entry, for prints Bambuddy did not record."""
    try:
        record = await print_service.create_print(
            db,
            name=body.name,
            status=body.status,
            started_at=body.started_at.replace(tzinfo=None),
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
    return _print_out(record)


@router.get("/prints/{print_id}", response_model=schemas.PrintOut)
async def get_print(print_id: int, _user: AdminUser, db: Db):
    return _print_out(await _get_print(db, print_id))


@router.patch("/prints/{print_id}", response_model=schemas.PrintOut)
async def update_print(print_id: int, body: schemas.PrintUpdate, _user: AdminUser, db: Db):
    record = await _get_print(db, print_id)
    for field in body.model_fields_set:
        setattr(record, field, getattr(body, field))
    await db.flush()
    return _print_out(record)


@router.delete("/prints/{print_id}", status_code=204)
async def delete_print(print_id: int, _user: AdminUser, db: Db):
    """Remove the module's copy. Bambuddy's own record is not touched; an
    imported print can be imported again."""
    await db.delete(await _get_print(db, print_id))


@router.put("/prints/{print_id}/allocations", response_model=schemas.PrintOut)
async def put_allocations(print_id: int, body: list[schemas.AllocationIn], _user: AdminUser, db: Db):
    """Assign a completed print to products. Mixed plates split by grams."""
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
        )
    except print_service.PrintError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _print_out(record)


# --- Products ---------------------------------------------------------------------


def _cost_out(cost: ProductCost) -> schemas.ProductCostOut:
    price = cost.price
    return schemas.ProductCostOut(
        batches=cost.batches,
        good_pieces=cost.good_pieces,
        rejected_pieces=cost.rejected_pieces,
        production_per_piece=cost.production_per_piece,
        labour_per_piece=cost.labour_per_piece,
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
        "labour_minutes": product.labour_minutes,
        "multiplier": product.multiplier,
        "rounding_rule": product.rounding_rule,
        "manual_price": product.manual_price,
        "active": product.active,
        "extras": [schemas.ExtraOut.model_validate(e) for e in product.extras],
        "cost": _cost_out(await product_cost(db, product, rate_set)),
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
async def list_products(_user: AdminUser, db: Db, include_inactive: bool = False):
    query = select(BizProduct).order_by(func.lower(BizProduct.name))
    if not include_inactive:
        query = query.where(BizProduct.active.is_(True))
    rate_set = await current_rate_set(db)
    return [await _product_out(db, p, rate_set) for p in (await db.execute(query)).scalars().all()]


@router.post("/products", response_model=schemas.ProductOut, status_code=201)
async def create_product(body: schemas.ProductIn, _user: AdminUser, db: Db):
    await _check_sku(db, body.sku or None)
    data = body.model_dump(exclude={"extras"})
    data["sku"] = data["sku"] or None
    data["rounding_rule"] = body.rounding_rule.value if body.rounding_rule else None
    product = BizProduct(**data, extras=[BizProductExtra(name=e.name, unit_cost=e.unit_cost) for e in body.extras])
    db.add(product)
    await db.flush()
    return await _product_out(db, product)


@router.get("/products/{product_id}", response_model=schemas.ProductDetailOut)
async def get_product(product_id: int, _user: AdminUser, db: Db):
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
async def update_product(product_id: int, body: schemas.ProductUpdate, _user: AdminUser, db: Db):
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
        elif field in ("labour_minutes", "active") and value is None:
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
async def delete_product(product_id: int, _user: AdminUser, db: Db):
    """Delete a product with no production history; deactivate it otherwise."""
    product = await _get_product(db, product_id)
    used = (await db.execute(select(BizAllocation.id).where(BizAllocation.product_id == product_id).limit(1))).first()
    if used:
        product.active = False
        return
    if product.photo_path:
        (_photo_dir() / product.photo_path).unlink(missing_ok=True)
    await db.delete(product)


@router.post("/products/{product_id}/photo", response_model=schemas.ProductOut)
async def put_product_photo(product_id: int, _user: AdminUser, db: Db, file: Annotated[UploadFile, File()]):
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
async def get_product_photo(product_id: int, _user: AdminUser, db: Db):
    product = await _get_product(db, product_id)
    path = _photo_dir() / (product.photo_path or "")
    if not product.photo_path or not path.is_file():
        raise HTTPException(status_code=404, detail="No photo")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.delete("/products/{product_id}/photo", status_code=204)
async def delete_product_photo(product_id: int, _user: AdminUser, db: Db):
    product = await _get_product(db, product_id)
    if product.photo_path:
        (_photo_dir() / product.photo_path).unlink(missing_ok=True)
        product.photo_path = None


# --- Quote ------------------------------------------------------------------------


@router.post("/quote", response_model=schemas.QuoteOut)
async def post_quote(body: schemas.QuoteIn, _user: AdminUser, db: Db):
    """Estimate cost and price from slicer numbers, before printing."""
    rate_set = await current_rate_set(db)
    result = costing.quote(
        costing.QuoteInput(
            grams_per_plate=body.grams_per_plate,
            eur_per_kg=body.eur_per_kg,
            print_seconds_per_plate=int(body.print_minutes_per_plate * 60),
            pieces_per_plate=body.pieces_per_plate,
            quantity=body.quantity,
            labour_minutes_per_piece=body.labour_minutes_per_piece,
            extras_per_piece=body.extras_per_piece,
            multiplier=body.multiplier,
            rounding_rule=body.rounding_rule,
        ),
        to_rates(rate_set),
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
