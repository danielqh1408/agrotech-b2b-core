from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from src.modules.finance.domain.entities import CapexAsset
from src.modules.finance.domain.enums import CapexAllocationMethod
from src.shared.kernel.value_objects import MoneyCOP


@dataclass(frozen=True, slots=True)
class ActiveFarmLotShare:
    lot_id: UUID
    head_count: int


@dataclass(frozen=True, slots=True)
class AssetLotAmortization:
    asset_id: UUID
    active_days: int
    daily_rate_cop: MoneyCOP
    allocated_amount_cop: MoneyCOP


def calculate_asset_amortization_for_lot(
    asset: CapexAsset,
    *,
    lot_id: UUID,
    period_start: date,
    as_of_date: date,
    active_farm_lots: Sequence[ActiveFarmLotShare],
) -> AssetLotAmortization:
    daily_rate = asset.daily_amortization_rate
    if not asset.is_active or as_of_date < period_start:
        return AssetLotAmortization(
            asset_id=asset.id,
            active_days=0,
            daily_rate_cop=daily_rate,
            allocated_amount_cop=MoneyCOP.zero(),
        )

    window_start = max(asset.start_date, period_start)
    window_end = min(asset.amortization_end_date, as_of_date)
    if window_end < window_start:
        return AssetLotAmortization(
            asset_id=asset.id,
            active_days=0,
            daily_rate_cop=daily_rate,
            allocated_amount_cop=MoneyCOP.zero(),
        )

    active_days = (window_end - window_start).days + 1
    if active_days >= asset.useful_life_days:
        raw_window_cost = MoneyCOP(asset.initial_cost_cop.amount)
    else:
        raw_window_cost = MoneyCOP(
            min(
                asset.initial_cost_cop.amount,
                daily_rate.amount * Decimal(active_days),
            )
        )

    if asset.target_lot_id is not None:
        allocated = raw_window_cost if asset.target_lot_id == lot_id else MoneyCOP.zero()
        return AssetLotAmortization(
            asset_id=asset.id,
            active_days=active_days,
            daily_rate_cop=daily_rate,
            allocated_amount_cop=allocated,
        )

    lot_entry = next((item for item in active_farm_lots if item.lot_id == lot_id), None)
    if lot_entry is None:
        return AssetLotAmortization(
            asset_id=asset.id,
            active_days=active_days,
            daily_rate_cop=daily_rate,
            allocated_amount_cop=MoneyCOP.zero(),
        )

    if asset.allocation_method == CapexAllocationMethod.BY_HEAD_COUNT:
        total_heads = sum(item.head_count for item in active_farm_lots if item.head_count > 0)
        if total_heads <= 0 or lot_entry.head_count <= 0:
            allocated = MoneyCOP.zero()
        else:
            allocated = MoneyCOP(
                (raw_window_cost.amount * Decimal(lot_entry.head_count))
                / Decimal(total_heads)
            )
    else:
        active_count = len(active_farm_lots)
        allocated = (
            MoneyCOP.zero() if active_count <= 0 else raw_window_cost.divide(active_count)
        )

    return AssetLotAmortization(
        asset_id=asset.id,
        active_days=active_days,
        daily_rate_cop=daily_rate,
        allocated_amount_cop=allocated,
    )


def calculate_total_capex_amortization_for_lot(
    assets: Sequence[CapexAsset],
    *,
    lot_id: UUID,
    period_start: date,
    as_of_date: date,
    active_farm_lots: Sequence[ActiveFarmLotShare],
) -> MoneyCOP:
    total = MoneyCOP.zero()
    for asset in assets:
        result = calculate_asset_amortization_for_lot(
            asset,
            lot_id=lot_id,
            period_start=period_start,
            as_of_date=as_of_date,
            active_farm_lots=active_farm_lots,
        )
        total = total + result.allocated_amount_cop
    return total.as_total()
