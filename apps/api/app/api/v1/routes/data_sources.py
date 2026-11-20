from __future__ import annotations

from connectors.config_validation import InvalidDataSourceConfigError, validate_data_source_config
from connectors.registry import create_adapter
from connectors.types import DataSourceKind
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import decrypt_secret, encrypt_secret
from app.models.data_source import DataSource
from app.schemas.data_source import (
    DataSourceCreate,
    DataSourceRead,
    DataSourceUpdate,
    TablesResponse,
    TestConnectionResult,
)

router = APIRouter(prefix="/data-sources", tags=["data-sources"])


async def _get_or_404(db: AsyncSession, data_source_id: str) -> DataSource:
    data_source = await db.get(DataSource, data_source_id)
    if data_source is None:
        raise HTTPException(status_code=404, detail="data source not found")
    return data_source


async def _build_adapter(data_source: DataSource):
    config = {**data_source.config, "credentials": decrypt_secret(data_source.credentials_encrypted)}
    return create_adapter(data_source.kind, config)


@router.get("", response_model=list[DataSourceRead])
async def list_data_sources(db: AsyncSession = Depends(get_db)) -> list[DataSource]:
    result = await db.execute(select(DataSource).order_by(DataSource.name))
    return list(result.scalars())


@router.post("", response_model=DataSourceRead, status_code=201)
async def create_data_source(
    payload: DataSourceCreate, db: AsyncSession = Depends(get_db)
) -> DataSource:
    if payload.is_default:
        await db.execute(update(DataSource).values(is_default=False))

    data_source = DataSource(
        name=payload.name,
        kind=payload.kind.value,
        config=payload.config,
        credentials_encrypted=encrypt_secret(payload.credentials),
        is_default=payload.is_default,
    )
    db.add(data_source)
    await db.commit()
    await db.refresh(data_source)
    return data_source


@router.get("/{data_source_id}", response_model=DataSourceRead)
async def get_data_source(data_source_id: str, db: AsyncSession = Depends(get_db)) -> DataSource:
    return await _get_or_404(db, data_source_id)


@router.patch("/{data_source_id}", response_model=DataSourceRead)
async def update_data_source(
    data_source_id: str, payload: DataSourceUpdate, db: AsyncSession = Depends(get_db)
) -> DataSource:
    data_source = await _get_or_404(db, data_source_id)

    if payload.name is not None:
        data_source.name = payload.name
    if payload.config is not None:
        try:
            validate_data_source_config(DataSourceKind(data_source.kind), payload.config)
        except InvalidDataSourceConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        data_source.config = payload.config
    if payload.credentials is not None:
        data_source.credentials_encrypted = encrypt_secret(payload.credentials)
    if payload.is_default is True:
        await db.execute(update(DataSource).values(is_default=False))
        data_source.is_default = True
    elif payload.is_default is False:
        data_source.is_default = False

    await db.commit()
    await db.refresh(data_source)
    return data_source


@router.delete("/{data_source_id}", status_code=204)
async def delete_data_source(data_source_id: str, db: AsyncSession = Depends(get_db)) -> None:
    data_source = await _get_or_404(db, data_source_id)
    await db.delete(data_source)
    await db.commit()


@router.post("/{data_source_id}/test", response_model=TestConnectionResult)
async def test_data_source(
    data_source_id: str, db: AsyncSession = Depends(get_db)
) -> TestConnectionResult:
    data_source = await _get_or_404(db, data_source_id)
    adapter = await _build_adapter(data_source)
    try:
        await adapter.test_connection()
    except Exception as exc:  # noqa: BLE001 - reported to the caller, not swallowed
        return TestConnectionResult(success=False, detail=str(exc))
    return TestConnectionResult(success=True, detail="connection OK")


@router.get("/{data_source_id}/tables", response_model=TablesResponse)
async def list_tables(data_source_id: str, db: AsyncSession = Depends(get_db)) -> TablesResponse:
    data_source = await _get_or_404(db, data_source_id)
    adapter = await _build_adapter(data_source)
    try:
        tables = await adapter.list_tables()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"could not list tables: {exc}") from exc
    return TablesResponse(tables=tables)
