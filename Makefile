.PHONY: dev test lint build docker-up

dev:
	correlateiq serve --host 127.0.0.1 --port 8000

test:
	pytest -v
	cd web && npm test

lint:
	ruff check correlateiq api fixtures tests
	mypy correlateiq api fixtures tests

build:
	cd web && npm run build

docker-up:
	docker compose up --build
