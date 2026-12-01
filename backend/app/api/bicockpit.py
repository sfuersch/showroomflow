from datetime import UTC, datetime
from secrets import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

from app.api.dependencies import DatabaseSession, bearer_scheme
from app.config import get_settings
from app.models import Dealership, ExportRun, ExportTransferSuccess, VehicleJob

router = APIRouter(prefix="/integrations/bicockpit", tags=["integrations"])


class PhotoExportLookup(BaseModel):
    vin: str = Field(pattern=r"^[A-Z0-9]{17}$")
    not_before_utc: AwareDatetime | None = Field(default=None, alias="notBeforeUtc")


class PhotoExportLookupBatch(BaseModel):
    vehicles: list[PhotoExportLookup] = Field(min_length=1, max_length=250)


def authorized_dealership(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UUID:
    settings = get_settings()
    secret = settings.bicockpit_export_token
    expected = secret.get_secret_value().encode() if secret else b""
    if (
        len(expected) < 32
        or settings.bicockpit_dealership_id is None
        or credentials is None
        or not compare_digest(credentials.credentials.encode(), expected)
    ):
        raise HTTPException(401, "Anmeldung erforderlich", headers={"WWW-Authenticate": "Bearer"})
    return settings.bicockpit_dealership_id


@router.post("/photo-exports")
def photo_exports(
    payload: PhotoExportLookupBatch,
    db: DatabaseSession,
    response: Response,
    dealership_id: Annotated[UUID, Depends(authorized_dealership)],
) -> dict[str, datetime]:
    response.headers["Cache-Control"] = "no-store"
    cutoffs = {vehicle.vin: vehicle.not_before_utc for vehicle in payload.vehicles}
    if len(cutoffs) != len(payload.vehicles):
        raise HTTPException(422, "Fahrgestellnummern dürfen nicht doppelt vorkommen.")

    query = (
        select(VehicleJob.vin, ExportTransferSuccess.transferred_at)
        .select_from(VehicleJob)
        .join(ExportRun, ExportRun.vehicle_job_id == VehicleJob.id)
        .join(ExportTransferSuccess, ExportTransferSuccess.export_run_id == ExportRun.id)
        .join(Dealership, Dealership.id == VehicleJob.dealership_id)
        .where(
            VehicleJob.dealership_id == dealership_id,
            Dealership.is_active.is_(True),
            VehicleJob.vin.in_(cutoffs),
        )
        .order_by(ExportTransferSuccess.transferred_at)
    )
    if all(cutoff is not None for cutoff in cutoffs.values()):
        earliest = min(cutoff for cutoff in cutoffs.values() if cutoff is not None)
        query = query.where(ExportTransferSuccess.transferred_at >= earliest)

    result: dict[str, datetime] = {}
    for vin, timestamp in db.execute(query):
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        cutoff = cutoffs[vin]
        if cutoff is None or timestamp >= cutoff:
            result.setdefault(vin, timestamp)
    return result
