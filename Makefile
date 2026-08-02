# Parite amaçlı task runner. Windows'ta make kurulu değilse aynı komutlar
# README'deki pnpm/uv karşılıklarıyla çalıştırılabilir.

.PHONY: install api-dev mobile-dev migrate lint typecheck test

install:
	corepack enable pnpm
	pnpm install
	uv sync --project apps/api

api-dev:
	uv run --project apps/api uvicorn app.main:app --reload

mobile-dev:
	pnpm --filter mobile start

migrate:
	uv run --project apps/api alembic upgrade head

lint:
	uv run --project apps/api ruff check .
	pnpm -r lint

typecheck:
	uv run --project apps/api pyright
	pnpm -r typecheck

test:
	uv run --project apps/api pytest
	pnpm -r test
