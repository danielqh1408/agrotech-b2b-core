# Module & File Index

Use this index for single-hop navigation to target files without scanning the repository.

## Bounded Context Map

| Scope / Module | PostgreSQL Schema | Owned Tables | Public Contract Path | Layer Paths |
| :--- | :--- | :--- | :--- | :--- |
| `shared` | `shared_outbox` | `outbox_events`, `outbox_deliveries` | `backend/src/shared/kernel/`, `backend/src/shared/outbox/` | `backend/src/shared/` |
| `identity` | `identity` | `organizations`, `users`, `organization_members` | `backend/src/modules/identity/contracts/` | `backend/src/modules/identity/{domain,application,infrastructure,contracts,presentation}/` |
| `production` | `production` | `farms`, `production_lots`, `livestock_events` | `backend/src/modules/production/contracts/` | `backend/src/modules/production/{domain,application,infrastructure,contracts,presentation}/` |
| `inventory` | `inventory` | `inventory_items`, `inventory_movements` | `backend/src/modules/inventory/contracts/` | `backend/src/modules/inventory/{domain,application,infrastructure,contracts,presentation}/` |
| `finance` | `finance` | `lot_expenses`, `capex_assets` | `backend/src/modules/finance/contracts/` | `backend/src/modules/finance/{domain,application,infrastructure,contracts,presentation}/` |
| `frontend` | — | — | `frontend/src/api/`, `frontend/src/i18n/` | `frontend/src/` |

## Exact File Inventory

### Root & Governance
- `.gitignore` — Excludes virtualenvs, caches, `node_modules`, build artifacts, and secrets.
- `.env.example` — Non-secret environment variable template (`POOLED_DB_URL`, `DIRECT_DB_URL`, `CORS_ALLOWED_ORIGINS`, `JWT_*`, `AUTH_COOKIE_*`, `VITE_API_BASE_URL`).
- `AGENTS.md` — Mandatory agent entry contract, hard laws, verification commands, and living changelog.
- `docs/MODULE_INDEX.md` — Bounded context and file inventory index.
- `docs/ARCHITECTURE.md` — Hexagonal topology, $0 COP cloud runtime, outbox lifecycle, and PWA client architecture.
- `docs/DOMAIN_INVARIANTS.md` — Deterministic `Decimal` math, CPP, CAPEX amortization, Breeding/Fattening break-even, mortality, pre-auction reservations, and `ProductionVerticalPort`.
- `docs/DATABASE_AND_RLS.md` — Schema isolation, fail-closed RLS, append-only triggers, and Neon runtime role provisioning.
- `docs/adr/001-modular-monolith-zero-cost.md` — Architectural Decision Record for the modular monolith on $0 COP tiers.

### Backend Core & Migrations (`backend/`)
- `backend/pyproject.toml` — Python 3.12+, FastAPI, SQLAlchemy 2.0 async, Alembic, Ruff, `mypy --strict`, and pytest configuration.
- `backend/requirements.txt` — Single-line `.` pointer for Render Free compatibility without duplicating `pyproject.toml` dependencies.
- `backend/.importlinter` — Enforces module contract isolation and pure `domain/` layer rules.
- `backend/alembic.ini` — Alembic CLI configuration pointing to `backend/alembic/`.
- `backend/alembic/env.py` — Offline/online migration runner using `get_direct_db_url()`.
- `backend/alembic/versions/001_initial_isolated_schemas.py` — Initial DDL for all 5 schemas, ENUMs, constraints, append-only triggers, and fail-closed RLS policies.
- `backend/scripts/provision_neon_runtime_role.sql` — Least-privilege `app_runtime` (`NOBYPASSRLS`) and `marketplace_runtime` provisioning script.
- `backend/src/main.py` — FastAPI entry point, `lifespan` startup outbox drain, `IdentityContainer`, `ProductionContainer`, and `InventoryContainer` composition root wiring, `OutboxPump` state binding, CORS middleware, router registration, and `GET /health`.
- `backend/src/shared/config.py` — Pydantic `Settings` (`POOLED_DB_URL`, `DIRECT_DB_URL`, `CORS_ALLOWED_ORIGINS`, `JWT_*`, `AUTH_COOKIE_*`).
- `backend/src/shared/database.py` — SQLAlchemy `Base`, pooled async engine (`statement_cache_size=0`), `get_direct_db_url()`, and `TenantUnitOfWork` (`SET LOCAL`, `organization_id` property).
- `backend/src/shared/kernel/errors.py` — `DomainError`, `InvariantViolationError`, `ConcurrencyConflictError`.
- `backend/src/shared/kernel/value_objects.py` — `MoneyCOP`, `WeightKg`, `Quantity` (`Decimal`, `ROUND_HALF_UP`, strict `float` rejection).
- `backend/src/shared/kernel/events.py` — Frozen `DomainEvent` envelope.
- `backend/src/shared/outbox/models.py` — `DeliveryStatus`, `OutboxEventModel`, and `OutboxDeliveryModel`.
- `backend/src/shared/outbox/registry.py` — `EventRegistry` mapping event types to idempotent consumers.
- `backend/src/shared/outbox/writer.py` — `OutboxWriter.stage()` for in-transaction event persistence.
- `backend/src/shared/outbox/pump.py` — `InProcessOutboxPump` (`BackgroundTasks` post-commit drain + `drain_on_startup()`).

### Bounded Contexts (`backend/src/modules/`)
- `identity`:
  - `backend/src/modules/identity/domain/enums.py` — `ActorRole` (`OWNER`, `MANAGER`, `OPERATOR`), `TokenType` (`ACCESS`, `REFRESH`), and `MemberRole` alias.
  - `backend/src/modules/identity/domain/exceptions.py` — `IdentityError`, `InvalidEmailError`, `WeakPasswordError`, `InvalidIdentityFieldError`, `DuplicateEmailError`, `DuplicateTaxIdError`, `InvalidCredentialsError`, `InvalidTokenError`, `InactiveAccountError`, `InsufficientRoleError`.
  - `backend/src/modules/identity/domain/value_objects.py` — `EmailAddress` (normalization and format validation).
  - `backend/src/modules/identity/domain/entities.py` — `Organization`, `User`, `OrganizationMember`, `ActorRecord`, `TokenClaims`, `TokenPair`.
  - `backend/src/modules/identity/domain/ports.py` — `IdentityRepositoryPort`, `PasswordHasherPort`, `TokenProviderPort`.
  - `backend/src/modules/identity/application/ports.py` — Re-exports `IdentityRepositoryPort`, `PasswordHasherPort`, `TokenProviderPort`.
  - `backend/src/modules/identity/application/dtos.py` — `RegisterOrganizationCommand`, `AuthenticateUserCommand`, `AuthSessionResult`, `CurrentActorProfile`.
  - `backend/src/modules/identity/application/use_cases/register_organization.py` — `RegisterOrganizationUseCase`.
  - `backend/src/modules/identity/application/use_cases/authenticate_user.py` — `AuthenticateUserUseCase`.
  - `backend/src/modules/identity/application/use_cases/refresh_session.py` — `RefreshSessionUseCase`.
  - `backend/src/modules/identity/application/use_cases/get_current_actor.py` — `GetCurrentActorUseCase`.
  - `backend/src/modules/identity/infrastructure/models.py` — `OrganizationModel`, `UserModel`, `OrganizationMemberModel`.
  - `backend/src/modules/identity/infrastructure/repository.py` — `SqlAlchemyIdentityRepository`.
  - `backend/src/modules/identity/infrastructure/password_hasher.py` — `Argon2PasswordHasher`.
  - `backend/src/modules/identity/infrastructure/token_provider.py` — `JwtTokenProvider`.
  - `backend/src/modules/identity/infrastructure/container.py` — `IdentityContainer` and `build_identity_container()`.
  - `backend/src/modules/identity/contracts/dtos.py` — `TenantActor`, `OrganizationSummary`, `MemberContext`.
  - `backend/src/modules/identity/contracts/dependencies.py` — `get_token_provider`, `get_current_actor`, `require_roles`, `get_tenant_uow`.
  - `backend/src/modules/identity/presentation/schemas.py` — `RegisterRequest`, `LoginRequest`, `ActorResponse`, `AuthTokenResponse`, `LogoutResponse`.
  - `backend/src/modules/identity/presentation/cookies.py` — `set_refresh_cookie`, `clear_refresh_cookie`.
  - `backend/src/modules/identity/presentation/dependencies.py` — FastAPI presentation dependency providers for `Settings` and `IdentityContainer` use cases.
  - `backend/src/modules/identity/presentation/router.py` — `/api/v1/auth` router (`POST /register`, `POST /login`, `POST /refresh`, `POST /logout`, `GET /me`).
- `production`:
  - `backend/src/modules/production/domain/enums.py` — `SectorType`, `LotType`, `LotStatus`, `MarketLockStatus`, `LivestockEventType`.
  - `backend/src/modules/production/domain/exceptions.py` — `ProductionError`, `ProductionValidationError`, `InvalidDaneMunicipalityCodeError`, `InvalidProductionFieldError`, `UnsupportedVerticalError`, `DisallowedLivestockEventError`, `InvalidTransferError`, `ProductionNotFoundError`, `FarmNotFoundError`, `ProductionLotNotFoundError`, `ProductionConflictError`, `DuplicateLotCodeError`, `ClosedLotMutationError`, `InsufficientAvailableHeadsError`, `LotCloseConflictError`, `ReservationConflictError`, `DuplicateClientEventError`.
  - `backend/src/modules/production/domain/value_objects.py` — `DaneMunicipalityCode`, `parse_area_hectares()`, `derive_market_lock_status()`, and `derive_transfer_client_event_ids()`.
  - `backend/src/modules/production/domain/entities.py` — `Farm`, `ProductionLot`, and `LivestockEvent`.
  - `backend/src/modules/production/domain/ports.py` — `ProductionVerticalPort`, `VerticalKPIResult`, `FarmRepositoryPort`, `ProductionLotRepositoryPort`, `LivestockEventRepositoryPort`, `ProductionOutboxPort`, `ProductionUnitOfWorkPort`.
  - `backend/src/modules/production/domain/strategies.py` — `BovineBreedingStrategy`, `BovineFatteningStrategy`, `VerticalRegistry`, and `build_default_vertical_registry()`.
  - `backend/src/modules/production/application/ports.py` — Re-exports `FarmRepositoryPort`, `ProductionLotRepositoryPort`, `LivestockEventRepositoryPort`, `ProductionOutboxPort`, `ProductionUnitOfWorkPort`, `ProductionVerticalPort`, `VerticalRegistry`.
  - `backend/src/modules/production/application/dtos.py` — Command/query/result DTOs and snapshot mappers (`to_farm_snapshot`, `to_lot_snapshot`, `to_livestock_event_snapshot`).
  - `backend/src/modules/production/application/use_cases/create_farm.py` — `CreateFarmUseCase`.
  - `backend/src/modules/production/application/use_cases/list_farms.py` — `ListFarmsUseCase`.
  - `backend/src/modules/production/application/use_cases/create_production_lot.py` — `CreateProductionLotUseCase`.
  - `backend/src/modules/production/application/use_cases/list_production_lots.py` — `ListProductionLotsUseCase`.
  - `backend/src/modules/production/application/use_cases/get_production_lot_detail.py` — `GetProductionLotDetailUseCase`.
  - `backend/src/modules/production/application/use_cases/record_livestock_event.py` — `RecordLivestockEventUseCase`.
  - `backend/src/modules/production/application/use_cases/transfer_weaned_calves.py` — `TransferWeanedCalvesUseCase`.
  - `backend/src/modules/production/application/use_cases/close_production_lot.py` — `CloseProductionLotUseCase`.
  - `backend/src/modules/production/application/use_cases/reserve_lot_offer.py` — `ReserveLotOfferUseCase`.
  - `backend/src/modules/production/application/use_cases/release_lot_offer.py` — `ReleaseLotOfferUseCase`.
  - `backend/src/modules/production/infrastructure/models.py` — `FarmModel`, `ProductionLotModel`, `LivestockEventModel`.
  - `backend/src/modules/production/infrastructure/repository.py` — `SqlAlchemyFarmRepository`, `SqlAlchemyProductionLotRepository`, `SqlAlchemyLivestockEventRepository`, `SqlAlchemyProductionOutboxAdapter`, `SqlAlchemyProductionUnitOfWork`.
  - `backend/src/modules/production/infrastructure/query_adapter.py` — `SqlAlchemyProductionQueryAdapter`.
  - `backend/src/modules/production/infrastructure/container.py` — `ProductionContainer`, `ProductionUoWFactory`, and `build_production_container()`.
  - `backend/src/modules/production/contracts/dtos.py` — `FarmSnapshot`, `LotSnapshot` (`LotSnapshotDTO`), `LivestockEventSnapshot`.
  - `backend/src/modules/production/contracts/ports.py` — `ProductionQueryPort`.
  - `backend/src/modules/production/contracts/events.py` — `LivestockEventRecordedV1`, `LotTransferredV1`, `WeaningCostTransferPayload`, `LotMortalityRecordedPayload`.
  - `backend/src/modules/production/presentation/schemas.py` — Strict Pydantic v2 schemas rejecting binary `float` and `bool` inputs.
  - `backend/src/modules/production/presentation/dependencies.py` — `OutboxPumpPort` and FastAPI presentation dependency providers for `ProductionContainer` and `ProductionUnitOfWorkPort`.
  - `backend/src/modules/production/presentation/router.py` — `/api/v1/{farms,lots,lots/transfers,lots/{lot_id},lots/{lot_id}/events,lots/{lot_id}/close}` routes.
- `inventory`:
  - `backend/src/modules/inventory/domain/enums.py` — `InventoryMovementType` (`PURCHASE`, `CONSUMPTION`, `ADJUSTMENT`).
  - `backend/src/modules/inventory/domain/exceptions.py` — `InventoryError`, `InvalidInventoryOperationError`, `InventoryNotFoundError`, `InventoryItemNotFoundError`, `TargetLotNotFoundError`, `InventoryConflictError`, `DuplicateInventoryItemError`, `InsufficientStockError`, `ClosedTargetLotError`, `DuplicateClientEventError`, and `ConcurrencyConflictError`.
  - `backend/src/modules/inventory/domain/value_objects.py` — `UnitOfMeasure`, `normalize_sku()`, `normalize_item_name()`, `normalize_notes()`, `require_aware_datetime()`, `require_non_negative_money()`, and `parse_signed_quantity_delta()`.
  - `backend/src/modules/inventory/domain/cpp_calculator.py` — `PurchaseValuationResult`, `ConsumptionValuationResult`, `AdjustmentValuationResult`, `calculate_purchase_cpp()`, `calculate_consumption_valuation()`, and `calculate_adjustment_valuation()`.
  - `backend/src/modules/inventory/domain/entities.py` — `InventoryItem` and `InventoryMovement`.
  - `backend/src/modules/inventory/domain/ports.py` — `InventoryItemRepositoryPort`, `InventoryMovementRepositoryPort`, `InventoryOutboxPort`, and `InventoryUnitOfWorkPort`.
  - `backend/src/modules/inventory/application/ports.py` — Re-exports `InventoryItemRepositoryPort`, `InventoryMovementRepositoryPort`, `InventoryOutboxPort`, and `InventoryUnitOfWorkPort`.
  - `backend/src/modules/inventory/application/dtos.py` — Command/query/result DTOs and snapshot mappers (`to_item_snapshot`, `to_movement_snapshot`).
  - `backend/src/modules/inventory/application/use_cases/_replay.py` — `resolve_movement_replay()` shared idempotency helper.
  - `backend/src/modules/inventory/application/use_cases/create_inventory_item.py` — `CreateInventoryItemUseCase`.
  - `backend/src/modules/inventory/application/use_cases/list_inventory_items.py` — `ListInventoryItemsUseCase`.
  - `backend/src/modules/inventory/application/use_cases/get_inventory_item_detail.py` — `GetInventoryItemDetailUseCase`.
  - `backend/src/modules/inventory/application/use_cases/list_inventory_movements.py` — `ListInventoryMovementsUseCase`.
  - `backend/src/modules/inventory/application/use_cases/record_inventory_purchase.py` — `RecordInventoryPurchaseUseCase`.
  - `backend/src/modules/inventory/application/use_cases/record_inventory_consumption.py` — `RecordInventoryConsumptionUseCase`.
  - `backend/src/modules/inventory/application/use_cases/record_inventory_adjustment.py` — `RecordInventoryAdjustmentUseCase`.
  - `backend/src/modules/inventory/infrastructure/models.py` — `InventoryItemModel` and `InventoryMovementModel`.
  - `backend/src/modules/inventory/infrastructure/repository.py` — `SqlAlchemyInventoryItemRepository`, `SqlAlchemyInventoryMovementRepository`, `SqlAlchemyInventoryOutboxAdapter`, and `SqlAlchemyInventoryUnitOfWork`.
  - `backend/src/modules/inventory/infrastructure/query_adapter.py` — `SqlAlchemyInventoryQueryAdapter`.
  - `backend/src/modules/inventory/infrastructure/container.py` — `InventoryContainer`, `InventoryUoWFactory`, `default_inventory_uow_factory()`, and `build_inventory_container()`.
  - `backend/src/modules/inventory/contracts/dtos.py` — `InventoryItemBalanceDTO`, `InventoryItemSnapshot`, and `InventoryMovementSnapshot`.
  - `backend/src/modules/inventory/contracts/ports.py` — `InventoryQueryPort`.
  - `backend/src/modules/inventory/contracts/events.py` — `INVENTORY_CONSUMED_V1`, `InventoryConsumedV1`, and `InventoryConsumptionPostedPayload`.
  - `backend/src/modules/inventory/presentation/schemas.py` — Strict Pydantic v2 request/response schemas rejecting binary `float` and `bool` inputs.
  - `backend/src/modules/inventory/presentation/dependencies.py` — `InventoryOutboxPumpPort` and FastAPI presentation dependency providers for `InventoryContainer` and `InventoryUnitOfWorkPort`.
  - `backend/src/modules/inventory/presentation/router.py` — `/api/v1/inventory/items*` routes (`items`, `{item_id}`, `{item_id}/movements`, `{item_id}/purchases`, `{item_id}/consumptions`, `{item_id}/adjustments`).
- `finance`:
  - `backend/src/modules/finance/domain/enums.py` — `ExpenseCategory`, `CapexAllocationMethod`.
  - `backend/src/modules/finance/application/ports.py` — `LotExpenseRepositoryPort`.
  - `backend/src/modules/finance/infrastructure/models.py` — `LotExpenseModel`, `CapexAssetModel`.
  - `backend/src/modules/finance/contracts/dtos.py` — `LotCostSummaryDTO`.
  - `backend/src/modules/finance/presentation/router.py` — `/api/v1/finance` router skeleton.

### Backend Tests (`backend/tests/unit/`)
- `backend/tests/unit/test_config_cors.py` — `CORS_ALLOWED_ORIGINS` parsing, JWT/cookie `Settings` security invariants, and `OutboxDeliveryModel.status` PostgreSQL ENUM tests.
- `backend/tests/unit/test_identity_domain.py` — `EmailAddress` normalization/validation, entity invariants, and `OrganizationMemberModel` PostgreSQL ENUM tests.
- `backend/tests/unit/test_identity_adapters.py` — `Argon2PasswordHasher`, `JwtTokenProvider`, and `SqlAlchemyIdentityRepository` race-condition `IntegrityError` mapping tests.
- `backend/tests/unit/test_identity_use_cases.py` — Unit tests for `RegisterOrganizationUseCase`, `AuthenticateUserUseCase`, `RefreshSessionUseCase`, and `GetCurrentActorUseCase`.
- `backend/tests/unit/test_identity_http_contracts.py` — FastAPI HTTP contract tests for `/api/v1/auth/*`, RBAC `require_roles`, `get_tenant_uow` `SET LOCAL` wiring, and cross-site cookie flags.
- `backend/tests/unit/test_inventory_domain.py` — `UnitOfMeasure`, SKU/name normalizers, `parse_signed_quantity_delta`, CPP math precision, zero-stock purchase, consumption valuation, adjustment rules, low-stock alerting, and `InventoryConsumedV1` serialization tests.
- `backend/tests/unit/test_inventory_adapters.py` — `inventory` ORM-to-DDL alignment, repository `IntegrityError` / optimistic lock translation, and `InventoryQueryPort` compliance tests.
- `backend/tests/unit/test_inventory_use_cases.py` — Unit tests for all 7 `inventory` use cases, `ProductionQueryPort` target lot validation, `client_event_id` idempotency, and `inventory.consumed.v1` outbox staging.
- `backend/tests/unit/test_inventory_http_contracts.py` — FastAPI HTTP contract tests for `/api/v1/inventory/items*`, RBAC, cross-tenant `SET LOCAL` isolation, strict float/bool `422` rejection, `409` conflicts, idempotent replays, and `BackgroundTasks` outbox scheduling.
- `backend/tests/unit/test_kernel_value_objects.py` — Quantization, arithmetic, negative checks, and `float`/`bool` `TypeError` tests.
- `backend/tests/unit/test_outbox_registry.py` — `EventRegistry` registration, duplicate rejection, and lookup tests.
- `backend/tests/unit/test_production_vertical_port.py` — `VerticalRegistry`, `BovineBreedingStrategy`, `BovineFatteningStrategy`, KPI break-even, and `TenantUnitOfWork` UUID validation tests.
- `backend/tests/unit/test_production_domain.py` — `DaneMunicipalityCode`, area validation, `ProductionLot` quantity conservation, `MarketLockStatus` transitions, biological delta invariants, lot closing rules, and UUIDv5 transfer key tests.
- `backend/tests/unit/test_production_adapters.py` — ORM-to-DDL alignment, repository `IntegrityError` and optimistic lock translation, `ProductionQueryPort` compliance, and `InProcessOutboxPump` delivery tests.
- `backend/tests/unit/test_production_use_cases.py` — Unit tests for all 10 `production` use cases, deterministic ascending UUID lock ordering, `client_event_id` idempotency, and offer reservation protection.
- `backend/tests/unit/test_production_http_contracts.py` — FastAPI HTTP contract tests for `/api/v1/farms` and `/api/v1/lots/*`, RBAC, cross-tenant `SET LOCAL` isolation, strict float/bool `422` rejection, `409` conflicts, idempotent replays, and `BackgroundTasks` outbox scheduling.

### Frontend PWA (`frontend/`)
- `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/tailwind.config.js`, `frontend/postcss.config.js`, `frontend/index.html`, `frontend/public/manifest-icon.svg`.
- `frontend/src/api/client.ts` — Typed `ApiClient`, `createClientEventId()`, and `createMutationEnvelope()`.
- `frontend/src/api/warmup.ts` — `warmupBackendHealth()` cold-start `/health` probe with `AbortController`.
- `frontend/src/i18n/types.ts` — English `TranslationDictionary` contract.
- `frontend/src/i18n/es-CO.ts` — Isolated Colombian Spanish (`es-CO`) UI copy.
- `frontend/src/i18n/index.ts` — `getTranslations()` resolver.
- `frontend/src/App.tsx`, `frontend/src/main.tsx`, `frontend/src/index.css` — Tailwind PWA shell.
