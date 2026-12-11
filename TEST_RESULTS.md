# Local verification

- Python syntax compilation: passed.
- JavaScript syntax check (`node --check`): passed.
- API smoke test (local Uvicorn, isolated test database, independent HTTP cookie sessions): passed. Authentication and authorization, create session, QR PNG response, independent participants, idempotent submission, four-question queue with three visible, answer/undo and audience status, session isolation, voting, moderation, CSV/XLSX exports, pause/end and persistence during requests were checked.
- Automated browser test: attempted using installed Chromium, but this environment blocked navigation to localhost (`ERR_BLOCKED_BY_ADMINISTRATOR`). The test script is provided for running on an unrestricted local computer. Visual layout, animation rendering, and full end-to-end browser operation remain unverified.
- Public HTTPS deployment, independent physical devices, public QR scanning, and capacity/load testing: not performed.

No test records or passwords are included in the delivered project.
