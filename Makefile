.PHONY: test lint jar

test:
	pytest -v

lint:
	ruff check correlateiq fixtures tests
	mypy correlateiq fixtures tests

jar:
	powershell -ExecutionPolicy Bypass -File jmeter-plugin/build-jar.ps1
