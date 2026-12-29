# Contributing to Anakin

Thanks for helping improve this experimental project. Please open an issue describing the problem, expected behavior, and reproduction steps before making significant changes.

## Local development

Use Windows, Python 3.11+, and Microsoft Edge. You can run the desktop with `python -m anakin desktop`. Use a separate test data directory so you do not expose or modify your personal journal. Run relevant tests with `python -m unittest discover -s tests`; some tests open isolated windows or require Windows speech components.

## Pull requests

- Keep each change focused and describe what it solves.
- Include tests or a reproducible verification procedure.
- Preserve explicit user consent and bounded workspace access.
- Do not include personal chat logs, credentials, API keys, local databases, or generated artifacts.
- Clearly distinguish verified behavior from expected behavior. Live microphone, provider availability and physical UI tests must be labelled accurately.

We welcome meaningful improvements to reliability, voice accessibility, interface quality, documentation and tests.
