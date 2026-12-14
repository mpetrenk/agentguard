# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).
While the version is 0.x, the project format and APIs may change between minor versions.

## [0.1.1] - 2026-12-13

### Added
- Documentation: getting started, how it works, writing policies, references for project files, `tools.json`, CLI,
  Python API and HTTP API, Claude integration, FAQ.
- `examples/rooms`: the smallest complete project, used by the tutorial.
- `agentguard --version` and help text for every command.
- `CONTRIBUTING.md`, `SECURITY.md`, `CITATION.cff`, issue and pull request templates, `py.typed`.

### Fixed
- `build/report.json` no longer records the absolute path of the LeanRDF binary.

## [0.1.0] - 2026-12-13

First public release.

### Added
- Three modules: facts (LeanRDF, certified class membership), reasoning (SMT rules checked by Z3, an emulation of
  Automated Reasoning checks), actions (Cedar).
- Projects built from any RDF ontology, plain-language policy documents and a tool catalog; no domain content in code.
- Build-time checks: schema validation, consistency, equivalence of two compilations, rules run on the project's data.
- Python API (`Guard`), CLI, HTTP API (`[server]` extra), Claude Agent SDK hook (`[claude]` extra).
- `agentguard setup leanrdf` to build and verify the LeanRDF checker.
- Deny reasons that state what the policy computes.
- Examples: library, retail, bi, clinic.

[0.1.1]: https://github.com/mpetrenk/agentguard/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/mpetrenk/agentguard/releases/tag/v0.1.0
