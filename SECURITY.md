# Security

## Report a problem

Please use **Security → Report a vulnerability** on this repository's GitHub page. Don't open a public issue. Include the steps to reproduce it and what an attacker could do.

## What is checked

The app was reviewed against the [OWASP Top 10 (2025)](https://owasp.org/Top10/2025/). This is a self-review, not a certification or an outside audit.

| OWASP category | What the app does | Checked by |
|---|---|---|
| A01 Broken access control | Every route except sign-in, health and public config needs a signed-in account; interviews open only for their owner | `test_security.py` |
| A02 Security misconfiguration | Content Security Policy and other security headers; API docs off by default; only listed sites may call the API | `test_security.py` |
| A03 Software supply chain failures | Pinned packages, GitHub Actions pinned to a commit, weekly Dependabot updates, `pip-audit` and `npm audit` | CI |
| A04 Cryptographic failures | Passwords hashed with PBKDF2-SHA256 (600,000 rounds); session tokens stored as hashes; provider keys encrypted | `test_security.py` |
| A05 Injection | Parameterized SQL; React escapes text; candidate code runs only in the visitor's own browser | `test_security.py`, CodeQL |
| A06 Insecure design | Upload size and type limits; recordings are deleted once transcribed | `test_security.py` |
| A07 Authentication failures | Limits on failed sign-ins and new accounts; 10-character passwords; a password change needs the old one and signs out other devices | `test_security.py` |
| A08 Software or data integrity failures | Lock files; Google sign-in tokens are checked for signature, audience and expiry | CodeQL |
| A09 Logging and alerting failures | Failed sign-ins and server errors are logged without passwords or keys. There is no automatic alerting yet | Review |
| A10 Mishandling of exceptional conditions | Visitors see a plain message; details stay in the server log | `test_security.py` |

## Known limits

- Sign-in limits are kept in memory, so they reset when the server restarts and assume one server process.
- The build tool (Create React App) is no longer maintained and has packages with known problems. They run only while building and are not sent to visitors.
- The page policy allows `eval` because the coding workspace runs the visitor's own code in a browser worker.
