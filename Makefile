.PHONY: db-up db-down migrate backend frontend dev test inspect-pdf

db-up:
	docker compose up -d db

db-down:
	docker compose down

migrate:
	cd backend && .venv/bin/alembic upgrade head

backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

frontend:
	cd frontend && npm run dev

test:
	cd backend && .venv/bin/pytest -v

inspect-pdf:
	cd backend && .venv/bin/python -m app.ingestion.inspect_pdf $(PDF)
