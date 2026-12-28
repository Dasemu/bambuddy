"""Prints: copy from Bambuddy's print log, manual entry, plate split."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business import costing
from backend.app.business.models import (
    PRINT_STATUSES,
    BizAllocation,
    BizPrint,
    BizPrintFilament,
    BizProduct,
    BizRateSet,
    BizSkippedPrint,
)
from backend.app.business.money import ZERO, quantize_unit, to_decimal
from backend.app.business.services.rates import current_rate_set, to_rates

# Upstream status -> ours. "stopped" is a print the user cancelled.
STATUS_MAP = {"completed": "completed", "failed": "failed", "cancelled": "cancelled", "stopped": "cancelled"}

# Bambuddy writes a run's energy, and may correct its end, shortly after it
# finishes. The automatic copy freezes costs, so it waits for that.
SETTLE_TIME = timedelta(minutes=15)


class PrintError(Exception):
    """A request about prints that cannot be carried out."""


@dataclass
class FilamentLine:
    grams: Decimal
    material: str | None = None
    color: str | None = None
    spool_ref: int | None = None
    eur_per_kg: Decimal | None = None  # None: the spool's price, else the default


async def spool_eur_per_kg(db: AsyncSession, spool_id: int | None) -> Decimal | None:
    """EUR/kg of an inventory spool. None when it has no price (0 is a free one)."""
    if spool_id is None:
        return None
    from backend.app.models.spool import Spool

    spool = await db.get(Spool, spool_id)
    if spool is not None and spool.cost_per_kg is not None:
        return quantize_unit(to_decimal(spool.cost_per_kg))
    return None


async def average_power_kw(db: AsyncSession, printer_id: int | None = None) -> Decimal:
    """Average draw while printing, from the prints a smart plug measured.

    Of one printer, or of all of them when ``printer_id`` is None. A printer
    never measured gets the general estimate, not another printer's average.
    """
    from backend.app.models.print_log import PrintLogEntry

    query = select(func.sum(PrintLogEntry.energy_kwh), func.sum(PrintLogEntry.duration_seconds)).where(
        PrintLogEntry.energy_kwh > 0, PrintLogEntry.duration_seconds > 0
    )
    if printer_id is not None:
        query = query.where(PrintLogEntry.printer_id == printer_id)
    kwh, seconds = (await db.execute(query)).one()
    if not kwh or not seconds:
        return costing.ESTIMATED_POWER_KW
    return to_decimal(kwh) * costing.SECONDS_PER_HOUR / to_decimal(seconds)


async def _build_filaments(db: AsyncSession, lines: list[FilamentLine], rates: costing.Rates):
    rows, uses = [], []
    for line in lines:
        if line.grams < 0:
            raise PrintError("grams cannot be negative")
        kg_price = line.eur_per_kg
        if kg_price is None:
            kg_price = await spool_eur_per_kg(db, line.spool_ref)
        if kg_price is None:
            kg_price = rates.filament_eur_per_kg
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
    energy_cost: Decimal | None = None,
    machine_cost: Decimal = ZERO,
    printer_id: int | None = None,
) -> BizPrint:
    """``energy_cost`` and ``machine_cost`` are amounts Bambuddy already recorded
    for the print. Without the first the rates apply; without the second the
    printer has no wear cost. ``printer_id`` is the upstream printer whose
    average power estimates the energy of an unmeasured print."""
    if status not in PRINT_STATUSES:
        raise PrintError(f"status must be one of {', '.join(PRINT_STATUSES)}")
    if duration_seconds < 0:
        raise PrintError("duration cannot be negative")
    rate_set = rate_set or await current_rate_set(db)
    rates = to_rates(rate_set)
    rows, uses = await _build_filaments(db, filaments, rates)
    power = await average_power_kw(db, printer_id) if measured_kwh is None else costing.ESTIMATED_POWER_KW
    cost = costing.plate_cost(uses, duration_seconds, measured_kwh, rates, wear=machine_cost, power_kw=power)
    if energy_cost is not None:
        cost = replace(cost, energy=energy_cost)
    record = BizPrint(
        source=source,
        print_log_entry_id=print_log_entry_id,
        upstream_archive_ref=upstream_archive_ref,
        name=name.strip() or "Impresión",
        status=status,
        started_at=started_at,
        duration_seconds=duration_seconds,
        total_grams=sum((u.grams for u in uses), ZERO),
        energy_kwh=quantize_unit(costing.energy_kwh(duration_seconds, measured_kwh, power)),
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


def entry_name(entry) -> str:
    name, quantity = entry.print_name or "Impresión", entry.quantity or 1
    return name if quantity == 1 else f"{name} ×{quantity}"


async def import_print_log_entry(db: AsyncSession, entry, rate_set: BizRateSet | None = None) -> BizPrint | None:
    """Copy one upstream print log entry. None when it is not a finished print."""
    status = STATUS_MAP.get(entry.status or "")
    if status is None or entry.started_at is None:
        return None
    measured = quantize_unit(to_decimal(entry.energy_kwh)) if entry.energy_kwh else None
    # What Bambuddy charged: energy at the price of the hours it was used, wear
    # at the printer's own rate. Both agree with its archive and statistics.
    has_energy_cost = measured is not None and entry.energy_cost is not None
    return await create_print(
        db,
        name=entry_name(entry),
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
        energy_cost=quantize_unit(to_decimal(entry.energy_cost)) if has_energy_cost else None,
        machine_cost=quantize_unit(to_decimal(entry.wear_cost)) if entry.wear_cost else ZERO,
        printer_id=entry.printer_id,
    )


def _settled(entry, now: datetime) -> bool:
    """Whether Bambuddy is done with the print's record. ``now`` is naive UTC."""
    end = entry.completed_at or entry.started_at
    return end is None or end <= now - SETTLE_TIME


async def settling_prints(db: AsyncSession) -> list:
    """Upstream entries that ended too recently for the automatic copy, newest first."""
    now = datetime.now(UTC).replace(tzinfo=None)
    entries = [e for e in await _new_entries(db, automatic=True) if not _settled(e, now)]
    return sorted(entries, key=lambda e: (e.started_at, e.id), reverse=True)


async def _new_entries(db: AsyncSession, since: datetime | None = None, *, automatic: bool = False) -> list:
    """Finished upstream prints without a copy here, oldest first."""
    from backend.app.models.print_log import PrintLogEntry

    copied = select(BizPrint.print_log_entry_id).where(BizPrint.print_log_entry_id.is_not(None))
    query = (
        select(PrintLogEntry)
        .where(PrintLogEntry.status.in_(tuple(STATUS_MAP)))
        .where(PrintLogEntry.started_at.is_not(None))
        .where(PrintLogEntry.id.not_in(copied))
        .order_by(PrintLogEntry.started_at, PrintLogEntry.id)
    )
    if automatic:
        query = query.where(PrintLogEntry.id.not_in(select(BizSkippedPrint.print_log_entry_id)))
    if since is not None:
        query = query.where(PrintLogEntry.started_at >= since)
    return list((await db.execute(query)).scalars().all())


async def import_new_prints(
    db: AsyncSession, since: datetime | None = None, *, automatic: bool = False
) -> list[BizPrint]:
    """Copy every finished upstream print not imported yet.

    ``automatic`` leaves out prints deleted from the module and those that
    ended less than SETTLE_TIME ago. Asked for by hand, both are copied.
    """
    entries = await _new_entries(db, since, automatic=automatic)
    if automatic:
        now = datetime.now(UTC).replace(tzinfo=None)
        entries = [e for e in entries if _settled(e, now)]
    if not entries:
        return []
    rate_set = await current_rate_set(db)
    created = []
    for entry in entries:
        record = await import_print_log_entry(db, entry, rate_set)
        if record is not None:
            created.append(record)
    if not automatic:
        await db.execute(delete(BizSkippedPrint).where(BizSkippedPrint.print_log_entry_id.in_([e.id for e in entries])))
    return created


async def delete_print(db: AsyncSession, record: BizPrint) -> None:
    """Delete the module's copy and keep the automatic import from bringing it back."""
    if record.print_log_entry_id is not None:
        db.add(BizSkippedPrint(print_log_entry_id=record.print_log_entry_id))
    await db.delete(record)


# --- Plate split ------------------------------------------------------------------


@dataclass
class AllocationRequest:
    product_id: int
    good: int
    rejected: int = 0
    grams_override: Decimal | None = None


async def set_allocations(
    db: AsyncSession, record: BizPrint, requests: list[AllocationRequest], personal: Decimal = ZERO
) -> BizPrint:
    """Replace the print's split and recompute the shares. ``personal`` grams are left out of them."""
    personal = quantize_unit(personal)
    if personal < 0 or (requests and personal and personal >= record.total_grams):
        raise PrintError("The personal grams must be fewer than the print's.")
    if record.is_expense and any(r.good for r in requests):
        raise PrintError("A failed or cancelled print has no good pieces.")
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
    record.allocations.clear()
    await db.flush()
    record.personal_part = personal if requests else ZERO
    shares = costing.split_amount(record.total_cost - record.cost_of(record.personal_part), weights)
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
