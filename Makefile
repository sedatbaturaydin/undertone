# Parite amaçlı task runner. Windows'ta make kurulu değilse aynı komutlar
# README'deki pnpm/uv karşılıklarıyla çalıştırılabilir.

.PHONY: install api-dev mobile-dev migrate lint typecheck test test-sql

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

# SQL entegrasyon testleri (tests/sql) gerçek Postgres istiyor; TEST_DATABASE_URL
# yoksa `test` hedefi onları sessizce ATLIYOR. Ayrı hedef, atlamanın gözden
# kaçmaması için: burada değişken zorunlu.
#   make test-sql TEST_DATABASE_URL=postgresql+asyncpg://...:5432/undertone_test
test-sql:
ifndef TEST_DATABASE_URL
	$(error TEST_DATABASE_URL gerekli -- adinda "test" gecen AYRI bir veritabani, bkz. apps/api/.env.example)
endif
	cd apps/api && TEST_DATABASE_URL="$(TEST_DATABASE_URL)" uv run pytest tests/sql tests/test_repositories.py
