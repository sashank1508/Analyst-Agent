.PHONY: install dev test clean docker-build docker-up docker-down migrate

install:
	pip install -r requirements.txt

dev:
	uvicorn main:app --host 0.0.0.0 --port 8080 --reload

worker:
	celery -A celery_app.celery_app worker -Q indexing --loglevel=info --concurrency=2

beat:
	celery -A celery_app.celery_app beat --loglevel=info

flower:
	celery -A celery_app.celery_app flower --port=5555

docker-build:
	docker-compose build

docker-up:
	docker-compose up -d

docker-down:
	docker-compose down

docker-logs:
	docker-compose logs -f

migrate:
	alembic upgrade head

test:
	pytest

clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	rm -rf .pytest_cache
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info/
