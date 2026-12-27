# Security rules for AI coding assistants

Based on the OpenSSF [Security-Focused Guide for AI Code Assistant Instructions](https://best.openssf.org/Security-Focused-Guide-for-AI-Code-Assistant-Instructions). Follow the OWASP Top 10.

- Treat every request field, file, model reply and web result as untrusted. Check type, length and format.
- New routes need `Depends(current_user)` and must check that the record belongs to that user. `test_security.py` fails for a route without sign-in.
- Use `?` placeholders for SQL values. Never build SQL from input.
- Read uploads with `security.read_upload`. Delete recordings once they are transcribed.
- Never put keys, passwords, recordings, databases or personal data in code, logs, tests or commits.
- Show visitors a plain error; write details to the log without secrets.
- Never use `eval`, `exec`, `pickle` or `shell=True` on the server, and never use `dangerouslySetInnerHTML`.
- Keep the Content Security Policy in `backend/security.py` as narrow as it is. Explain any addition.
- Before adding a package, check that it exists, is maintained and is needed. Pin its version. Pin GitHub Actions to a commit.
- Add a negative test for each security-relevant change, run the tests, then review your own change for problems before finishing.
