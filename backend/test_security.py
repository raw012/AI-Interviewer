"""Negative tests: each one tries something the app must refuse. Grouped by OWASP Top 10 (2025) category."""

import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("AI_INTERVIEWER_DB", os.path.join(tempfile.mkdtemp(), "security-test.db"))
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ["STUDIO_NO_REFRESH"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import security  # noqa: E402
import storage  # noqa: E402

PASSWORD = "correct horse battery"


class SecurityTest(unittest.TestCase):
    def setUp(self):
        for limiter in (security.login_pair, security.login_visitor, security.login_account, security.new_accounts):
            limiter._events.clear()
        self.client = TestClient(main.app, raise_server_exceptions=False)

    def account(self, name):
        email = f"{name}-{os.urandom(4).hex()}@example.com"
        res = self.client.post("/auth/register", json={"email": email, "password": PASSWORD})
        self.assertEqual(res.status_code, 200, res.text)
        return email, {"Authorization": f"Bearer {res.json()['token']}"}

    # A01 Broken access control
    def test_every_route_needs_sign_in_except_the_public_ones(self):
        public = {"/health", "/auth/register", "/auth/login", "/auth/google", "/studio/config"}
        checked = 0
        for path, methods in main.app.openapi()["paths"].items():
            for method in methods:
                if path in public:
                    continue
                res = self.client.request(method.upper(), re.sub(r"\{\w+\}", "1", path))
                self.assertEqual(res.status_code, 401, f"{method} {path} answered {res.status_code}")
                checked += 1
        self.assertGreater(checked, 40)

    def test_one_account_cannot_open_anothers_interview(self):
        _, owner = self.account("owner")
        _, other = self.account("other")
        user = self.client.get("/auth/me", headers=owner).json()
        owner_id = user.get("user", user)["id"]
        main.sessions["private"] = {"session_id": "private", "user_id": owner_id, "history": []}
        for method, url in (("GET", "/summary/private"), ("POST", "/cancel/private"), ("GET", "/history/private/answers")):
            self.assertEqual(self.client.request(method, url, headers=other).status_code, 404, url)

    # A02 Security misconfiguration
    def test_headers_on_pages_and_errors(self):
        for url in ("/health", "/auth/me"):
            headers = self.client.get(url).headers
            self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
            self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_api_docs_are_hidden(self):
        for url in ("/docs", "/redoc", "/openapi.json"):
            self.assertNotIn("openapi", self.client.get(url).text.lower())

    def test_other_sites_cannot_call_the_api(self):
        res = self.client.get("/health", headers={"Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", res.headers)

    # A04 Cryptographic failures
    def test_passwords_and_tokens_are_not_stored_as_given(self):
        email, headers = self.account("hash")
        with storage.connection() as db:
            dump = "\n".join(db.iterdump())
        self.assertNotIn(PASSWORD, dump)
        self.assertNotIn(headers["Authorization"].split()[1], dump)

    def test_old_password_hashes_are_upgraded(self):
        email, _ = self.account("old")
        with mock.patch.object(storage, "PASSWORD_ITERATIONS", 1000):
            weak = storage._password_hash(PASSWORD)
        with storage.connection() as db:
            db.execute("UPDATE users SET password_hash=? WHERE email=?", (weak, email))
        self.assertEqual(self.client.post("/auth/login", json={"email": email, "password": PASSWORD}).status_code, 200)
        with storage.connection() as db:
            stored = db.execute("SELECT password_hash FROM users WHERE email=?", (email,)).fetchone()[0]
        self.assertTrue(stored.startswith("600000$"))

    # A05 Injection
    def test_sql_in_sign_in_fields_does_nothing(self):
        for text in ("' OR '1'='1", "x'; DROP TABLE users; --"):
            res = self.client.post("/auth/login", json={"email": text, "password": text})
            self.assertEqual(res.status_code, 401)
        self.account("still-works")

    # A07 Authentication failures
    def test_weak_or_huge_passwords_are_refused(self):
        for password in ("", "short", "123456789", "x" * 257):
            res = self.client.post("/auth/register", json={"email": "weak@example.com", "password": password})
            self.assertEqual(res.status_code, 400, len(password))

    def test_guessing_a_password_is_cut_off(self):
        email, _ = self.account("target")
        codes = [self.client.post("/auth/login", json={"email": email, "password": f"guess {i}"}).status_code for i in range(9)]
        self.assertEqual(codes, [401] * 8 + [429])
        blocked = self.client.post("/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("retry-after", blocked.headers)

    def test_unknown_email_and_wrong_password_look_the_same(self):
        email, _ = self.account("known")
        a = self.client.post("/auth/login", json={"email": email, "password": "wrong password"})
        b = self.client.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong password"})
        self.assertEqual((a.status_code, a.json()), (b.status_code, b.json()))

    def test_bad_tokens_are_refused(self):
        for value in ("", "Bearer", "Bearer ", "Bearer nope", "Basic abc"):
            self.assertEqual(self.client.get("/auth/me", headers={"Authorization": value}).status_code, 401, value)

    def test_changing_a_password_needs_the_old_one_and_signs_out_others(self):
        email, first = self.account("change")
        second = {"Authorization": "Bearer " + self.client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["token"]}
        new = {"new_password": "another long password"}
        self.assertEqual(self.client.patch("/studio/account", json=new, headers=first).status_code, 403)
        self.assertEqual(self.client.patch("/studio/account", json={**new, "current_password": PASSWORD}, headers=first).status_code, 200)
        self.assertEqual(self.client.get("/auth/me", headers=first).status_code, 200)
        self.assertEqual(self.client.get("/auth/me", headers=second).status_code, 401)

    # Uploads
    def test_wrong_and_oversized_uploads_are_refused(self):
        _, headers = self.account("files")
        send = lambda url, name, data: self.client.post(url, headers=headers, files={"file": (name, io.BytesIO(data))}).status_code
        self.assertEqual(send("/resume", "resume.exe", b"MZ"), 400)
        self.assertEqual(send("/resume", "resume.pdf", b"<script>alert(1)</script>"), 400)
        self.assertEqual(send("/recording-review", "clip.sh", b"#!/bin/sh"), 400)
        with mock.patch.object(main, "MAX_RESUME_BYTES", 10):
            self.assertEqual(send("/resume", "resume.pdf", b"%PDF-" + b"0" * 20), 413)

    # A10 Mishandling of exceptional conditions
    def test_errors_hide_details_and_recordings_are_deleted(self):
        _, headers = self.account("errors")
        uploads = Path(main.__file__).parent / "uploads"
        before = set(uploads.glob("*")) if uploads.exists() else set()
        with mock.patch.object(main, "transcribe_audio", side_effect=RuntimeError("secret path /srv/key")):
            res = self.client.post("/recording-review", headers=headers, files={"file": ("clip.mp3", io.BytesIO(b"ID3data"))})
        self.assertEqual(res.status_code, 500)
        self.assertNotIn("secret", res.text)
        self.assertEqual(set(uploads.glob("*")), before)

    def test_voice_ids_cannot_change_the_address(self):
        import providers
        from unittest import mock
        with mock.patch.object(providers.httpx, "post") as post:
            for voice in ("../../user", "abcdefgh/../../user", "abcdefgh?x=1", "abcdefgh\n", ""):
                with self.assertRaises(ValueError, msg=voice):
                    providers._elevenlabs_voice("Hello", "key", voice)
            post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
