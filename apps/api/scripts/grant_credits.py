"""Bir kullanıcıya elle kredi verir.

Kullanıcı bazlı muafiyet bayrağı yerine bunu tercih ettik (spec §6.2): bayrak
production'a sızdığında sessizce bedava kredi dağıtan bir KOD YOLU olur; bu ise
yalnızca VERİ yazar. Ölçüm hesabı bu şekilde besleniyor ve ölçüm turları
tüketimini gerçekten harcadığı için tüketim dürüst ölçülüyor.

Çalıştırma:
    PYTHONPATH=. uv run python scripts/grant_credits.py <user_id> <miktar> --reason "gerekçe"

Örnek (ölçüm hesabı):
    PYTHONPATH=. uv run python scripts/grant_credits.py \
        2179e599-4dad-4905-80bf-37012aa161b2 500 --reason "olcum hesabi"
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.repositories.sql import SqlCreditRepository
from app.services.credits.service import CreditService


async def main() -> None:
    parser = argparse.ArgumentParser(description="Kullanıcıya kredi ekler")
    parser.add_argument("user_id")
    parser.add_argument("amount", type=int)
    parser.add_argument("--reason", required=True, help="Ledger'a yazılacak gerekçe")
    args = parser.parse_args()

    if args.amount <= 0:
        parser.error("miktar pozitif olmalı")

    settings = get_settings()
    maker = get_sessionmaker()
    if maker is None:
        raise SystemExit("DATABASE_URL tanımlı değil")

    async with maker() as session:
        service = CreditService(
            SqlCreditRepository(session),
            welcome_amount=settings.credits_welcome_amount,
            monthly_amount=settings.credits_monthly_amount,
            now=lambda: datetime.now(UTC),
        )
        await service.grant(args.user_id, amount=args.amount, reason=args.reason)
        balance = await service.balance(args.user_id)

    print(
        f"{args.user_id}: +{args.amount} kredi ({args.reason}). "
        f"Yeni bakiye: free={balance.free_balance} paid={balance.paid_balance}"
    )


if __name__ == "__main__":
    asyncio.run(main())
