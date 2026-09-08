# Tests

Test suites for TruthLens.

## Categories

- `unit/` — Unit tests for individual components
- `integration/` — Integration tests (RAG pipeline, tools, agent)
- `evaluation/` — 30+ scenario evaluation test set
- `edge/` — Edge cases, adversarial inputs, failure scenarios

## Running

```bash
# All tests
pytest

# With coverage
pytest --cov=src

# Evaluation scenarios only
pytest tests/evaluation/
```
