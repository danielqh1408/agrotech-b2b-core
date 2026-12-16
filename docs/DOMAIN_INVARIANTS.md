# Domain Invariants & Deterministic Formulas

## 1. Numeric Precision & Type Safety (`backend/src/shared/kernel/value_objects.py`)
- All monetary (`MoneyCOP`), biological mass (`WeightKg`), and stock (`Quantity`) calculations use `decimal.Decimal` with `ROUND_HALF_UP`.
- **Internal calculation precision:** `0.0001` (4 decimal places) to eliminate intermediate rounding drift during unit-cost division and proration.
- **COP reporting / total precision:** `0.01` (2 decimal places) via `MoneyCOP.to_total_cop()` and `MoneyCOP.as_total()`.
- **Strict float/bool rejection:** Passing a Python `float` or `bool` to `MoneyCOP`, `WeightKg`, `Quantity`, `MoneyCOP.from_total`, `MoneyCOP.multiply`, or `MoneyCOP.divide` MUST raise `TypeError`. Non-finite values (`NaN`, `Infinity`) raise `ValueError`. Negative `WeightKg` or `Quantity` or division by zero raises `InvariantViolationError` (`backend/src/shared/kernel/errors.py`).

## 2. Inventory Weighted Moving Average Cost (CPP)
For each `InventoryItemModel` (`inventory.inventory_items`), let:
- `Q_prev = current_stock` (`Quantity`, non-negative)
- `C_prev = avg_unit_cost_cop` (`MoneyCOP`, non-negative)

1. **`PURCHASE` (`quantity_delta = Q_in > 0`, `unit_cost_cop = C_in >= 0`):**
   - Total purchase value: `V_in = Q_in * C_in`
   - New stock: `Q_next = Q_prev + Q_in`
   - New weighted average unit cost:
     `C_next = ((Q_prev * C_prev) + V_in) / Q_next` (quantized to `0.0001`, `ROUND_HALF_UP`).
2. **`CONSUMPTION` (`quantity_delta = -Q_out`, `Q_out > 0`, `target_lot_id IS NOT NULL`):**
   - Requires `Q_prev >= Q_out` (otherwise `InvariantViolationError`).
   - Stock decreases: `Q_next = Q_prev - Q_out`.
   - `avg_unit_cost_cop` remains unchanged (`C_next = C_prev`).
   - Movement cost: `total_cost_cop = Q_out * C_prev`.
   - Stages an outbox event (`InventoryConsumedV1` (`inventory.consumed.v1`) / `InventoryConsumptionPostedPayload` in `backend/src/modules/inventory/contracts/events.py`) so `finance` creates a `lot_expenses` record with category `INVENTORY_CONSUMPTION` and deduplication key `(organization_id, source_event_id)`.
3. **`ADJUSTMENT`:** Adjusts `current_stock` with explicit audit notes; positive adjustments preserve or update unit cost cleanly without violating `current_stock >= 0`.

## 3. Linear CAPEX Daily Amortization & Proration
For each `CapexAssetModel` (`finance.capex_assets`) with `initial_cost_cop`, `useful_life_months > 0`, `start_date`, `allocation_method` (`backend/src/modules/finance/domain/enums.py`), and optional `target_lot_id`:
- Useful life in days (30-day commercial month convention):
  `life_days = Decimal(useful_life_months) * Decimal("30")`
- Daily amortization rate:
  `daily_capex_cop = (initial_cost_cop / life_days)` (quantized to `0.0001`, `ROUND_HALF_UP`).
- Total active days within an evaluation window `[window_start, window_end]` where `active_start = max(start_date, window_start)` and `amortization_end = start_date + life_days - 1`:
  `window_capex_cop = daily_capex_cop * Decimal(active_days)`.
- **Proration across `ACTIVE` lots on each day:**
  1. If `target_lot_id IS NOT NULL`: `100%` of `daily_capex_cop` is assigned to `target_lot_id`.
  2. If `allocation_method == BY_HEAD_COUNT`:
     `lot_share = daily_capex_cop * (Decimal(lot_head_count) / Decimal(total_active_heads))` (where `total_active_heads > 0`).
  3. If `allocation_method == EQUAL_PER_LOT`:
     `lot_share = daily_capex_cop / Decimal(active_lot_count)` (where `active_lot_count > 0`).

## 4. Breeding vs. Fattening Break-Even & Internal Cost Transfer
Let `total_cumulative_cost` for a lot equal `direct_expenses + allocated_capex + transferred_in_cost - transferred_out_cost` (with all amounts in `MoneyCOP`).

1. **`BREEDING` Lot (`LotType.BREEDING`):**
   - Primary output metric is cost per weaned calf (`WEANING` / `INTERNAL_TRANSFER_OUT`):
     `breeding_unit_break_even_cop = total_cumulative_cost / Decimal(weaned_head_count)` (requires `weaned_head_count > 0`).
   - `CULL_SALE` revenues (culled breeding cows) offset net breeding cycle cost when computing net calf break-even.
2. **`FATTENING` Lot (`LotType.FATTENING`):**
   - Cost per active head:
     `unit_break_even_cop = total_cumulative_cost / Decimal(current_head_count)` (requires `current_head_count > 0`).
   - Cost per live kilogram:
     `biomass_break_even_cop = total_cumulative_cost / current_total_weight_kg` (requires `current_total_weight_kg > 0`).
   - Average Daily Gain (ADG, kg/head/day) over elapsed days `elapsed_days > 0`:
     `adg_kg = (current_total_weight_kg - initial_total_weight_kg) / (Decimal(avg_head_count) * Decimal(elapsed_days))`.
3. **Internal Breeding-to-Fattening Transfer (Zero Double Counting):**
   - On `WEANING` / `INTERNAL_TRANSFER_OUT` of `k` heads from a `BREEDING` lot to a `FATTENING` lot (`INTERNAL_TRANSFER_IN`), the transferred cost basis (`WeaningCostTransferPayload` in `backend/src/modules/production/contracts/events.py`) is `allocated_cost = k * breeding_unit_cost_cop`.
   - `BREEDING` lot reduces its unallocated cumulative cost by `allocated_cost`, and `FATTENING` lot records `allocated_cost` as its opening transfer cost basis (`source_event_id` deduplicated). Organization-wide total cost remains conserved.

## 5. Mortality (`DEATH`) Economic Accounting
- When `d` animals die in a lot (`DEATH`, `head_delta = -d`), the sunk cost already accumulated by the lot is **never erased** from financial ledgers.
- **Surviving-head absorption:** Remaining `current_head_count - d` animals absorb 100% of `total_cumulative_cost`, automatically raising `unit_break_even_cop` and `biomass_break_even_cop`.
- **Economic mortality loss metric:** Calculated as `economic_loss = Decimal(d) * pre_death_unit_cost_cop` and emitted via `LotMortalityRecordedPayload` (`backend/src/modules/production/contracts/events.py`) for operational loss reporting without double-deducting expenses.

## 6. Pre-Auction Reservation & Concurrency Invariants
Every `production.production_lots` row enforces at the PostgreSQL constraint layer (`backend/alembic/versions/001_initial_isolated_schemas.py`):
- `current_head_count >= 0`, `available_quantity >= 0`, `committed_quantity >= 0`
- **Conservation law:** `available_quantity + committed_quantity = current_head_count`
- `market_lock_status` (`UNLOCKED`, `RESERVED`, `LOCKED`):
  - `UNLOCKED`: `committed_quantity == 0`
  - `RESERVED`: `0 < committed_quantity < current_head_count` or partial reservation active
  - `LOCKED`: `available_quantity == 0` and `committed_quantity == current_head_count` (or explicit full-lot hold)
- All lot balance updates and inventory stock updates check and increment `version` using optimistic concurrency (`ConcurrencyConflictError` on stale `version`).

## 7. Extensible Sector Strategy (`ProductionVerticalPort`)
- `backend/src/modules/production/domain/ports.py` defines the pure-Python `ProductionVerticalPort` protocol and `ProductionVerticalFactory` (Strategy + Factory pattern) keyed by `SectorType` (`LIVESTOCK_BOVINE`, `AQUACULTURE`, `CROP` in `backend/src/modules/production/domain/enums.py`).
- Adding a new agricultural vertical requires registering a new `ProductionVerticalPort` adapter in `ProductionVerticalFactory` without modifying core lot or financial ledgers (Open-Closed Principle).
