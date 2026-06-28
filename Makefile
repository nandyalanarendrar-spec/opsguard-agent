.PHONY: install playground run test

install:
	.venv/Scripts/python -m pip install --pre -e .

playground:
	.venv/Scripts/adk web app --host 127.0.0.1 --port 18081 --reload_agents

run:
	.venv/Scripts/uvicorn app.fast_api_app:app --host 127.0.0.1 --port 8080

test:
	.venv/Scripts/pytest tests/
