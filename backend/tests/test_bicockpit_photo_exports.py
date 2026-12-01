from datetime import UTC, datetime
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api import bicockpit
from app.config import Settings
from app.database import Base, get_db
from app.models import Dealership, ExportRun, ExportTransferSuccess, VehicleJob


def test_bicockpit_returns_first_success_in_requested_period_and_dealership(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    tenant, other_tenant = uuid4(), uuid4()
    token = "test-token-" * 4
    config = Settings(bicockpit_export_token=token, bicockpit_dealership_id=tenant)
    monkeypatch.setattr(bicockpit, "get_settings", lambda: config)
    vin = "WF0EXXTTRELT42912"
    other_vin = "WF0EXXTTRELT42913"

    def day(number: int) -> datetime:
        return datetime(2026, 11, number, tzinfo=UTC)

    with Session(engine) as db:
        db.add_all([Dealership(id=tenant, name="Own"), Dealership(id=other_tenant, name="Other")])
        for owner, job_vin, version, days in [
            (tenant, vin, 1, [1]),
            (tenant, vin, 2, [10, 12]),
            (other_tenant, vin, 1, [8]),
            (other_tenant, other_vin, 1, [9]),
        ]:
            job = VehicleJob(
                id=uuid4(),
                dealership_id=owner,
                vin=job_vin,
                version=version,
                brand="Ford",
                location_id=uuid4(),
                created_by_id=uuid4(),
            )
            # A failed retry must not hide a prior successful transfer of the same ZIP.
            run = ExportRun(
                id=uuid4(),
                vehicle_job_id=job.id,
                zip_filename="images.zip",
                transfer_status="failed",
                transferred_at=day(days[-1]),
            )
            db.add_all([job, run])
            db.add_all(
                ExportTransferSuccess(export_run_id=run.id, transferred_at=day(n)) for n in days
            )
        db.commit()

    def database():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(bicockpit.router)
    app.dependency_overrides[get_db] = database
    payload = {
        "vehicles": [
            {"vin": vin, "notBeforeUtc": day(7).isoformat()},
            {"vin": other_vin},
        ]
    }
    endpoint = "/integrations/bicockpit/photo-exports"
    with TestClient(app) as client:
        assert client.post(endpoint, json=payload).status_code == 401
        response = client.post(endpoint, json=payload, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert list(response.json()) == [vin]
        assert datetime.fromisoformat(response.json()[vin]) == day(10)
