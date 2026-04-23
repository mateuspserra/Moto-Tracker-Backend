import unittest
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from flask import jsonify
from app import app
from auth import jwt_required, make_token
import jwt as pyjwt


if "_jwt_probe" not in app.view_functions:
    @app.route("/_test/jwt-probe")
    @jwt_required
    def _jwt_probe():
        return jsonify({"ok": True})


class HealthRoutesTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_health_alias(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("status"), "ok")
        self.assertIn("ts", payload)

    def test_health_api(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("status"), "ok")
        self.assertIn("ts", payload)

    def test_readiness_alias(self):
        response = self.client.get("/readiness")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get("ok"))
        self.assertIn(payload.get("status"), ("ok", "degraded"))
        self.assertEqual(payload.get("checks", {}).get("db"), "ok")
        self.assertIn(payload.get("checks", {}).get("redis"), ("ok", "degraded"))

    def test_readiness_returns_503_when_db_is_unavailable(self):
        with patch("app.db.session.execute", side_effect=RuntimeError("db down")):
            response = self.client.get("/api/readiness")

        self.assertEqual(response.status_code, 503)
        payload = response.get_json()
        self.assertFalse(payload.get("ok"))
        self.assertEqual(payload.get("status"), "error")
        self.assertEqual(payload.get("checks", {}).get("db"), "error")

    def test_make_token_can_include_admin_claim(self):
        token = make_token(123, is_admin=True)
        payload = pyjwt.decode(
            token,
            options={"verify_signature": False},
            algorithms=["HS256"],
        )
        self.assertEqual(payload.get("user_id"), 123)
        self.assertTrue(payload.get("is_admin"))

    def test_jwt_required_accepts_recent_future_iat(self):
        future_iat = datetime.now(timezone.utc) + timedelta(seconds=30)
        token = pyjwt.encode(
            {
                "user_id": 123,
                "iat": future_iat,
                "exp": future_iat + timedelta(days=1),
            },
            os.environ.get("JWT_SECRET_KEY", "dev-only-jwt-not-for-production-32b"),
            algorithm="HS256",
        )
        response = self.client.get(
            "/_test/jwt-probe",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("ok"))


if __name__ == "__main__":
    unittest.main()
