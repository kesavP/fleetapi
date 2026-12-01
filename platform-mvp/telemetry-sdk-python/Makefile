# src/fleet_telemetry/_generated is generated from ../telemetry-client/api/openapi.json by openapi-python-client (pinned) and committed,
# so users need no generator. Do not edit it by hand: change the API description and run make generate.
GENERATOR       ?= openapi-python-client==0.29.1
PYTHON_IMAGE    ?= python:3.12-slim
OUT             := src/fleet_telemetry/_generated

.PHONY: generate check-generated test
generate:
	docker run --rm --user $$(id -u):$$(id -g) -e HOME=/tmp -e PIP_DISABLE_PIP_VERSION_CHECK=1 -v "$(CURDIR)/..":/w -w /w/telemetry-sdk-python $(PYTHON_IMAGE) \
	  sh -c 'python -m venv /tmp/g && /tmp/g/bin/pip install -q "$(GENERATOR)" && PATH=/tmp/g/bin:$$PATH \
	    openapi-python-client generate --path ../telemetry-client/api/openapi.json --meta none --output-path $(OUT) --overwrite \
	      --config generator.yaml --fail-on-warning'

# Regenerates and fails if the committed code differs from what the API description gives.
check-generated: generate
	git diff --exit-code -- $(OUT)
	test -z "$$(git status --porcelain -- $(OUT))"

test:
	python -m pytest -q
