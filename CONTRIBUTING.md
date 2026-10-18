# Contributing

Contributions are provided under the project's AGPL-3.0-only license. Submit only code and assets you have permission to contribute under those terms.

Use this repository's Issues tab for bugs and focused feature requests. Include:

- FitFix version, OrcaSlicer version/build, operating system and the exact steps.
- Expected behavior and the visible result or diagnostic error.
- Whether the problem occurs with the generated demo part.

Screenshots and a minimal model help. Share only files you are allowed to publish; remove private project details and access tokens from logs. Do not include printer credentials.

Build before tests. Run `python -m unittest discover -s . -p 'test_*.py'` and `node test_viewer.js`. Keep geometry edits separate from host/UI code. Preserve original models, the 0.25 mm minimum, world-unit handling, explicit import routing and no-auto-retry behavior. Do not introduce print commands or automatic new plates in a fitting change.

Use generated regression fixtures to demonstrate geometry bugs. Keep native application checks separate from mocked host tests and physical fit results.
