.PHONY: test lint jar install

test:
	pytest -v

lint:
	ruff check correlateiq fixtures tests
	mypy correlateiq fixtures tests

jar:
	powershell -ExecutionPolicy Bypass -File realtime-plugin/build-jar.ps1

install:
	powershell -ExecutionPolicy Bypass -File realtime-plugin/install-to-jmeter.ps1
