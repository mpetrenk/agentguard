# Contributing to agentguard

Thanks for your interest. Bug reports, examples from new domains, and fixes are all welcome.

## Development setup

```bash
git clone https://github.com/mpetrenk/agentguard && cd agentguard
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,server,claude]"
agentguard setup leanrdf
pytest -q
```

The test suite runs offline. Tests that need LeanRDF are skipped if the binary is missing; CI builds it, so they
run there.

## Ground rules

- **No domain content in the library.** Class, property, entity or tool names from a specific domain belong in a
  project under `examples/`, never in `agentguard/`. `tests/test_generic.py::test_no_domain_terms_in_code` enforces
  this.
- **Fail closed.** New code paths that cannot establish a fact or decision must deny, not allow.
- **Tests for behavior changes.** Add a case to an example's `cases.json` or a unit test.
- **Keep examples' `build/` reproducible.** If you change compilation, rebuild the affected examples
  (`agentguard --project examples/<name> build`, then `warm`), review the output, and commit it without
  `audit.jsonl`.

## Pull requests

1. Open an issue first for larger changes, so we can agree on the approach.
2. Keep pull requests focused; describe what changed and how you tested it.
3. Make sure `pytest -q` passes and update the docs and `CHANGELOG.md` (under "Unreleased").

## Adding an example

An example is a project directory: `agentguard.json`, `ontology.ttl`, `policies/`, `tools.json`, `cases.json`, and
a built `build/`. Add it to the table in `examples/README.md` and the README.

## License

By contributing, you agree that your contributions are licensed under the Apache License 2.0.
