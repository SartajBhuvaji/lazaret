# lazaret
#
# Thin wrapper over tox. tox.ini holds the real definitions and CI runs the same
# environments, so `make check` and CI cannot disagree.

.PHONY: help install check lint fmt type test cov build clean paper

help:
	@echo 'Targets:'
	@echo '  install    editable install with the dev extras, plus pre-commit hooks'
	@echo '  check      lint + type + tests on the current interpreter'
	@echo '  lint       ruff check and format --check'
	@echo '  fmt        reformat and autofix in place'
	@echo '  type       mypy'
	@echo '  test       pytest on the current interpreter'
	@echo '  cov        tests with a coverage report'
	@echo '  build      build the wheel and sdist into dist/ and run twine check'
	@echo '  clean      remove caches and build output'
	@echo '  paper      build docs/latex/main.pdf'

install:
	pip install -e ".[dev]"
	pre-commit install

check:
	tox -e lint,type,py

lint:
	tox -e lint

fmt:
	tox -e fmt

type:
	tox -e type

test:
	tox -e py

cov:
	tox -e cov

build:
	python -m build
	twine check --strict dist/*

clean:
	rm -rf build dist .tox .ruff_cache .pytest_cache .mypy_cache htmlcov .coverage coverage.xml
	find . -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

paper:
	cd docs/latex && if command -v latexmk >/dev/null; then latexmk -pdf -interaction=nonstopmode main.tex; else tectonic -X compile main.tex; fi
