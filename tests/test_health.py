import unittest

from app import app
from auth import make_token
import jwt as pyjwt


class HealthRoutesTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_health_alias(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get("ok"))
        self.assertIn("ts", payload)

    def test_health_api(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get("ok"))
        self.assertIn("ts", payload)

    def test_make_token_can_include_admin_claim(self):
        token = make_token(123, is_admin=True)
        payload = pyjwt.decode(
            token,
            options={"verify_signature": False},
            algorithms=["HS256"],
        )
        self.assertEqual(payload.get("user_id"), 123)
        self.assertTrue(payload.get("is_admin"))


if __name__ == "__main__":
    unittest.main()
