.PHONY: test format site serve

test:
	mypy
	ruff check pianist tests
	ruff format --check pianist tests
	pytest --cov=pianist

format:
	ruff check --fix pianist tests
	ruff format pianist tests

site:
	python -m pianist site _site

serve:
	python -m pianist serve
