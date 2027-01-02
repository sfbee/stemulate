.PHONY: build test-build test clean

build:
	python3 scripts/build-test-app.py

test-build:
	python3 scripts/build-test-app.py --fixed

test:
	PYTHONPATH=src .venv/bin/python -m unittest discover -s tests

clean:
	python3 scripts/build-test-app.py --clean
