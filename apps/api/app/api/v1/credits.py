"""Kredi bakiyesi ucu."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies import CreditServiceDep, CurrentUser
from app.schemas.credits import CreditBalance

router = APIRouter(prefix="/credits", tags=["credits"])


@router.get("", response_model=CreditBalance)
async def get_credits(user: CurrentUser, credits: CreditServiceDep) -> CreditBalance:
    # Hesabı olmayan kullanıcı burada açılıyor ve hoş geldin paketini alıyor:
    # ana ekranın ilk açılışı kullanıcıyı kredili yapmalı, üretim denemesini
    # beklememeli (spec §6.4).
    return await credits.balance(user.id)
