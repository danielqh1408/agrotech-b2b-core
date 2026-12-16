from src.modules.finance.application.dtos import (
    DeactivateCapexAssetCommand,
    to_capex_asset_snapshot,
)
from src.modules.finance.contracts.dtos import CapexAssetSnapshot
from src.modules.finance.domain.exceptions import (
    CapexAssetNotFoundError,
    ConcurrencyConflictError,
)
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort


class DeactivateCapexAssetUseCase:
    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        command: DeactivateCapexAssetCommand,
    ) -> CapexAssetSnapshot:
        async with uow:
            asset = await uow.capex_assets.get_by_id_for_update(command.asset_id)
            if asset is None:
                raise CapexAssetNotFoundError(
                    f"CAPEX asset '{command.asset_id}' was not found"
                )
            if (
                command.expected_version is not None
                and asset.version != command.expected_version
            ):
                raise ConcurrencyConflictError("CAPEX asset version conflict")

            await uow.capex_assets.delete_with_optimistic_lock(
                asset.id,
                expected_version=asset.version,
            )
            deactivated = asset.deactivate()

        return to_capex_asset_snapshot(deactivated)
