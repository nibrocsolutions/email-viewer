.PHONY: test dev up

test:
	python3 -m pytest

dev:
	ENV=development python3 -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8066

up:
	docker compose up --build
