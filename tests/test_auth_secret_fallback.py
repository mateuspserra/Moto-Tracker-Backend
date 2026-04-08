import os
import unittest
from unittest.mock import patch

from app import app, db
from auth import make_token
from models import User


class JwtSecretFallbackTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()

        with app.app_context():
            db.drop_all()
            db.create_all()
            user = User(email='fallback@example.com', name='Fallback User')
            user.set_password('senha123456')
            db.session.add(user)
            db.session.commit()
            self.user_id = user.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_previous_jwt_secret_keeps_old_tokens_valid(self):
        with patch.dict(
            os.environ,
            {
                'JWT_SECRET_KEY': 'previous-secret',
                'JWT_SECRET_KEY_PREVIOUS': '',
                'JWT_SECRET_KEY_FALLBACKS': '',
            },
            clear=False,
        ):
            with app.app_context():
                token = make_token(self.user_id, is_admin=False)

        with patch.dict(
            os.environ,
            {
                'JWT_SECRET_KEY': 'current-secret',
                'JWT_SECRET_KEY_PREVIOUS': '',
                'JWT_SECRET_KEY_FALLBACKS': '',
            },
            clear=False,
        ):
            response = self.client.get(
                '/api/me',
                headers={'Authorization': f'Bearer {token}'},
            )
            self.assertEqual(response.status_code, 401)

        with patch.dict(
            os.environ,
            {
                'JWT_SECRET_KEY': 'current-secret',
                'JWT_SECRET_KEY_PREVIOUS': 'previous-secret',
                'JWT_SECRET_KEY_FALLBACKS': '',
            },
            clear=False,
        ):
            response = self.client.get(
                '/api/me',
                headers={'Authorization': f'Bearer {token}'},
            )
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertEqual(payload['email'], 'fallback@example.com')


if __name__ == '__main__':
    unittest.main()
