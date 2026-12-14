.PHONY: setup test build synth deploy

REGION ?= mx-central-1
CDK = npx --yes aws-cdk@2

setup:
	cd backend && uv venv -q -p 3.12 .venv && uv pip install -q -p .venv -r requirements-dev.txt
	cd infra && uv venv -q -p 3.12 .venv && uv pip install -q -p .venv -r requirements-dev.txt

test:
	cd backend && .venv/bin/python -m pytest -q
	cd infra && .venv/bin/python -m pytest -q

build:
	rm -rf build/lambda && mkdir -p build/lambda
	uv pip install -q --target build/lambda -r backend/requirements.txt \
		--python-platform aarch64-manylinux2014 --python-version 3.12 --only-binary :all:
	cp -r backend/yaquedo backend/handlers build/lambda/
	find build/lambda -name __pycache__ -prune -exec rm -rf {} +

synth: build
	cd infra && CDK_DEFAULT_REGION=$(REGION) $(CDK) synth --quiet

deploy: build
	cd infra && CDK_DEFAULT_REGION=$(REGION) $(CDK) deploy --require-approval never $(CDK_ARGS)
