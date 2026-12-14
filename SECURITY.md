# Security policy

agentguard is a guardrail library, so flaws that let a call through when it should be denied are security issues.

## Reporting a vulnerability

Please **do not open a public issue**. Report privately through GitHub:
**Security → Report a vulnerability** on https://github.com/mpetrenk/agentguard
([private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).

Include the version, a minimal project or steps that reproduce the problem, and the decision you expected.
You can expect an acknowledgement within 7 days.

## In scope

- A tool call is allowed although the compiled rules, the facts, or default-deny should have denied it.
- A malformed request, crafted entity id or argument changes a decision (for example, injection into Cedar or SMT).
- A missing or failing component (LeanRDF, Z3, Cedar) leads to an allow.

## Out of scope

- Rules that the LLM compiled incorrectly from your policy text. Reviewing compiled rules is part of using
  agentguard; see [Writing policies](docs/writing-policies.md). Please do report it if the build's checks should have
  caught the problem.
- The HTTP server's lack of authentication, which is documented.

## Supported versions

Only the latest release receives fixes while the project is at 0.x.
