.PHONY: build test clean

build:
	python3 scripts/build-test-app.py

test:
	PYTHONPATH=src .venv/bin/python -m unittest discover -s tests

clean:
	python3 scripts/build-test-app.py --clean
