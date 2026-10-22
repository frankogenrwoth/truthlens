# Tests

Automated tests currently live in `tests/unit/`. They use Python's `unittest`
test cases and can be discovered and run with pytest.

## Coverage areas

The current suite covers application use cases and the investigation pipeline,
agent budgets and tools, API-independent guardrails, corpus chunking, prompt
and tool invocation, user interaction, memory behavior, SQLite persistence and
retention, verdict formatting, and the Week 7 evaluation harness and rescore
logic. These tests are organized in one directory; there are no separate
integration, evaluation, or edge test directories at present.

## Running

The automated tests use the runtime dependencies in `requirements.txt` and
pytest 9.1.1 as the test runner. Pytest is a development/test dependency, so it
is installed separately rather than included in the application's runtime
requirements. There is no separate development requirements file or pytest
configuration in the repository.

From the repository root, create and activate a virtual environment, then
install the dependencies:

```text
python -m venv .venv
```

Activate it in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Or on Linux/macOS:

```sh
source .venv/bin/activate
```

Install the project and test dependencies, then run the suite:

```bash
python -m pip install -r requirements.txt
python -m pip install pytest==9.1.1
python -m pytest tests/unit/
```
