"""Prints: copy from Bambuddy's print log, manual entry, plate split."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business import costing
from backend.app.business.models import (
    PRINT_STATUSES,
    BizAllocation,
    BizPrint,
    BizPrintFilament,
    BizProduct,
    BizRateSet,
    BizSpoolPrice,
)
from backend.app.business.money import ZERO, quantize_unit, to_decimal
from backend.app.business.services.rates import current_rate_set, to_rates

# Upstream status -> ours. "stopped" is a print the user cancelled.
STATUS_MAP = {"completed": "completed", "failed": "failed", "cancelled": "cancelled", "stopped": "cancelled"}


class PrintError(Exception):
    """A request about prints that cannot be carried out."""


@dataclass
class FilamentLine:
    grams: Decimal
    material: str | None = None
    color: str | None = None
    spool_ref: int | None = None
    eur_per_kg: Decimal | None = None  # None: look up spool price, else the rate default


async def spool_eur_per_kg(db: AsyncSession, spool_id: int | None) -> Decimal | None:
    """EUR/kg for an upstream spool: our roll price, else upstream cost_per_kg."""
    if spool_id is None:
        return None
    price = (await db.execute(select(BizSpoolPrice).where(BizSpoolPrice.spool_id == spool_id))).scalar_one_or_none()
    if price is not None and price.roll_grams > 0:
        return quantize_unit(price.roll_price / price.roll_grams * 1000)
    from backend.app.models.spool import Spool

    spool = await db.get(Spool, spool_id)
    if spool is not None and spool.cost_per_kg:
        return quantize_unit(to_decimal(spool.cost_per_kg))
    return None


async def _build_filaments(db: AsyncSession, lines: list[FilamentLine], rates: costing.Rates):
    rows, uses = [], []
    for line in lines:
        if line.grams < 0:
            raise PrintError("grams cannot be negative")
        kg_price = line.eur_per_kg
        if kg_price is None:
            kg_price = await spool_eur_per_kg(db, line.spool_ref) or rates.filament_eur_per_kg
        use = costing.FilamentUse(line.grams, kg_price)
        uses.append(use)
        rows.append(
            BizPrintFilament(
                material=line.material,
                color=line.color,
                spool_ref=line.spool_ref,
                grams=line.grams,
                eur_per_kg=kg_price,
                cost=costing.filament_cost([use]),
            )
        )
    return rows, uses


async def create_print(
    db: AsyncSession,
    *,
    name: str,
    status: str,
    started_at: datetime,
    duration_seconds: int,
    filaments: list[FilamentLine],
    measured_kwh: Decimal | None = None,
    source: str = "manual",
    print_log_entry_id: int | None = None,
    upstream_archive_ref: int | None = None,
    thumbnail_path: str | None = None,
    notes: str | None = None,
    rate_set: BizRateSet | None = None,
) -> BizPrint:
    if status not in PRINT_STATUSES:
        raise PrintError(f"status must be one of {', '.join(PRINT_STATUSES)}")
    if duration_seconds < 0:
        raise PrintError("duration cannot be negative")
    rate_set = rate_set or await current_rate_set(db)
    rates = to_rates(rate_set)
    rows, uses = await _build_filaments(db, filaments, rates)
    cost = costing.plate_cost(uses, duration_seconds, measured_kwh, rates)
    record = BizPrint(
        source=source,
        print_log_entry_id=print_log_entry_id,
        upstream_archive_ref=upstream_archive_ref,
        name=name.strip() or "Impresión",
        status=status,
        started_at=started_at,
        duration_seconds=duration_seconds,
        total_grams=sum((u.grams for u in uses), ZERO),
        energy_kwh=quantize_unit(costing.energy_kwh(duration_seconds, measured_kwh, rates)),
        energy_measured=measured_kwh is not None,
        filament_cost=cost.filament,
        energy_cost=cost.energy,
        machine_cost=cost.machine,
        total_cost=cost.total,
        rate_set_id=rate_set.id,
        thumbnail_path=thumbnail_path,
        notes=notes,
        filaments=rows,
        allocations=[],
    )
    db.add(record)
    await db.flush()
    return record


# --- Import from Bambuddy -------------------------------------------------------


async def _upstream_filament_lines(db: AsyncSession, entry) -> list[FilamentLine]:
    """Grams per filament for an upstream print log entry.

    1. Spool usage rows recorded for this run (exact spool, so exact price).
    2. The 3MF's per-slot grams, scaled to the grams the print really used.
    3. One line with the total grams.
    """
    from backend.app.models.archive import PrintArchive
    from backend.app.models.spool_usage_history import SpoolUsageHistory

    total = to_decimal(entry.filament_used_grams) if entry.filament_used_grams else ZERO
    if entry.archive_id and entry.started_at:
        end = entry.completed_at or entry.started_at + timedelta(seconds=entry.duration_seconds or 0)
        usage = (
            (
                await db.execute(
                    select(SpoolUsageHistory)
                    .where(SpoolUsageHistory.archive_id == entry.archive_id)
                    .where(SpoolUsageHistory.created_at >= entry.started_at - timedelta(minutes=1))
                    .where(SpoolUsageHistory.created_at <= end + timedelta(minutes=30))
                    .order_by(SpoolUsageHistory.id)
                )
            )
            .scalars()
            .all()
        )
        lines = [
            FilamentLine(grams=quantize_unit(to_decimal(u.weight_used)), spool_ref=u.spool_id)
            for u in usage
            if u.weight_used and u.weight_used > 0
        ]
        if lines:
            from backend.app.models.spool import Spool

            for line in lines:
                spool = await db.get(Spool, line.spool_ref) if line.spool_ref else None
                if spool is not None:
                    line.material, line.color = spool.material, spool.color_name
            return lines

        archive = await db.get(PrintArchive, entry.archive_id)
        slots = ((archive.extra_data or {}).get("filament_slots") if archive else None) or []
        slot_lines = [
            FilamentLine(grams=to_decimal(s["used_g"]), material=s.get("type"), color=s.get("color"))
            for s in slots
            if isinstance(s, dict) and s.get("used_g")
        ]
        planned = sum((line.grams for line in slot_lines), ZERO)
        if slot_lines and planned > 0:
            factor = total / planned if total > 0 else Decimal(1)
            for line in slot_lines:
                line.grams = quantize_unit(line.grams * factor)
            return slot_lines

    return [FilamentLine(grams=quantize_unit(total), material=entry.filament_type, color=entry.filament_color)]


async def import_print_log_entry(db: AsyncSession, entry, rate_set: BizRateSet | None = None) -> BizPrint | None:
    """Copy one upstream print log entry. None when it is not a finished print."""
    status = STATUS_MAP.get(entry.status or "")
    if status is None or entry.started_at is None:
        return None
    measured = quantize_unit(to_decimal(entry.energy_kwh)) if entry.energy_kwh else None
    quantity = entry.quantity or 1
    name = entry.print_name or "Impresión"
    return await create_print(
        db,
        name=name if quantity == 1 else f"{name} ×{quantity}",
        status=status,
        started_at=entry.started_at,
        duration_seconds=int(entry.duration_seconds or 0),
        filaments=await _upstream_filament_lines(db, entry),
        measured_kwh=measured,
        source="bambuddy",
        print_log_entry_id=entry.id,
        upstream_archive_ref=entry.archive_id,
        thumbnail_path=entry.thumbnail_path,
        rate_set=rate_set,
    )


async def import_new_prints(db: AsyncSession, since: datetime | None = None) -> list[BizPrint]:
    """Copy every finished upstream print not imported yet."""
    from backend.app.models.print_log import PrintLogEntry

    imported = set((await db.execute(select(BizPrint.print_log_entry_id))).scalars().all())
    query = (
        select(PrintLogEntry)
        .where(PrintLogEntry.status.in_(tuple(STATUS_MAP)))
        .where(PrintLogEntry.started_at.is_not(None))
        .order_by(PrintLogEntry.started_at, PrintLogEntry.id)
    )
    if since is not None:
        query = query.where(PrintLogEntry.started_at >= since)
    rate_set = await current_rate_set(db)
    created = []
    for entry in (await db.execute(query)).scalars().all():
        if entry.id in imported:
            continue
        record = await import_print_log_entry(db, entry, rate_set)
        if record is not None:
            created.append(record)
    return created


# --- Plate split ------------------------------------------------------------------


@dataclass
class AllocationRequest:
    product_id: int
    good: int
    rejected: int = 0
    grams_override: Decimal | None = None


async def set_allocations(db: AsyncSession, record: BizPrint, requests: list[AllocationRequest]) -> BizPrint:
    """Replace the print's split between products and recompute the shares."""
    if requests and record.is_expense:
        raise PrintError("Failed and cancelled prints are a general expense and cannot be assigned to products.")
    seen = set()
    products = {}
    for req in requests:
        if req.product_id in seen:
            raise PrintError("Each product can appear only once per print.")
        seen.add(req.product_id)
        if req.good < 0 or req.rejected < 0 or req.good + req.rejected == 0:
            raise PrintError("Each product needs at least one piece, and counts cannot be negative.")
        if req.grams_override is not None and req.grams_override < 0:
            raise PrintError("grams cannot be negative")
        product = await db.get(BizProduct, req.product_id)
        if product is None:
            raise PrintError(f"Product {req.product_id} does not exist.")
        products[req.product_id] = product

    inputs = [
        costing.AllocationInput(
            good=r.good,
            rejected=r.rejected,
            reference_grams_per_piece=products[r.product_id].reference_grams,
            grams_override=r.grams_override,
        )
        for r in requests
    ]
    weights = costing.allocation_weights(inputs)
    shares = costing.split_amount(record.total_cost, weights)
    record.allocations.clear()
    await db.flush()
    for req, weight, share in zip(requests, weights, shares, strict=True):
        record.allocations.append(
            BizAllocation(
                product_id=req.product_id,
                product=products[req.product_id],
                good=req.good,
                rejected=req.rejected,
                grams_override=req.grams_override,
                grams=quantize_unit(weight),
                cost_share=share,
                unit_cost=costing.unit_production_cost(share, req.good),
            )
        )
    await db.flush()
    return record
