from __future__ import annotations

from appdb import get_db
from appdb.models import AIProvider
from appdb.security import decrypt_secret, encrypt_secret, mask_secret
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.ai_provider import AIProviderCreate, AIProviderRead, AIProviderUpdate

router = APIRouter(prefix="/ai-providers", tags=["ai-providers"])


def _to_read(provider: AIProvider) -> AIProviderRead:
    masked = mask_secret(decrypt_secret(provider.api_key_encrypted)) if provider.api_key_encrypted else None
    return AIProviderRead(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,
        default_model=provider.default_model,
        base_url=provider.base_url,
        api_key_masked=masked,
        is_default=provider.is_default,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


async def _get_or_404(db: AsyncSession, provider_id: str) -> AIProvider:
    provider = await db.get(AIProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="AI provider not found")
    return provider


@router.get("", response_model=list[AIProviderRead])
async def list_ai_providers(db: AsyncSession = Depends(get_db)) -> list[AIProviderRead]:
    result = await db.execute(select(AIProvider).order_by(AIProvider.name))
    return [_to_read(p) for p in result.scalars()]


@router.post("", response_model=AIProviderRead, status_code=201)
async def create_ai_provider(
    payload: AIProviderCreate, db: AsyncSession = Depends(get_db)
) -> AIProviderRead:
    if payload.is_default:
        await db.execute(update(AIProvider).values(is_default=False))

    provider = AIProvider(
        name=payload.name,
        kind=payload.kind.value,
        default_model=payload.default_model,
        base_url=payload.base_url,
        api_key_encrypted=encrypt_secret(payload.api_key) if payload.api_key else None,
        is_default=payload.is_default,
    )
    db.add(provider)
    await db.commit()
    await db.refresh(provider)
    return _to_read(provider)


@router.get("/{provider_id}", response_model=AIProviderRead)
async def get_ai_provider(provider_id: str, db: AsyncSession = Depends(get_db)) -> AIProviderRead:
    return _to_read(await _get_or_404(db, provider_id))


@router.patch("/{provider_id}", response_model=AIProviderRead)
async def update_ai_provider(
    provider_id: str, payload: AIProviderUpdate, db: AsyncSession = Depends(get_db)
) -> AIProviderRead:
    provider = await _get_or_404(db, provider_id)

    if payload.name is not None:
        provider.name = payload.name
    if payload.default_model is not None:
        provider.default_model = payload.default_model
    if payload.base_url is not None:
        provider.base_url = payload.base_url
    if payload.api_key is not None:
        provider.api_key_encrypted = encrypt_secret(payload.api_key)
    if payload.is_default is True:
        await db.execute(update(AIProvider).values(is_default=False))
        provider.is_default = True
    elif payload.is_default is False:
        provider.is_default = False

    await db.commit()
    await db.refresh(provider)
    return _to_read(provider)


@router.delete("/{provider_id}", status_code=204)
async def delete_ai_provider(provider_id: str, db: AsyncSession = Depends(get_db)) -> None:
    provider = await _get_or_404(db, provider_id)
    await db.delete(provider)
    await db.commit()
