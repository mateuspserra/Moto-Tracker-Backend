import os
import unittest
from unittest.mock import patch

from app import app, db
from auth import make_token, _admin_bypass_auth_enabled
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
            admin = User(email='admin@example.com', name='Admin User', is_admin=True)
            admin.set_password('admin123456')
            db.session.add(user)
            db.session.add(admin)
            db.session.commit()
            self.user_id = user.id
            self.admin_user_id = admin.id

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

    def test_admin_bypass_defaults_to_false_in_production(self):
        with patch.dict(
            os.environ,
            {
                'RAILWAY_ENVIRONMENT': 'production',
                'FLASK_ENV': 'production',
                'ADMIN_BYPASS_AUTH': '',
            },
            clear=False,
        ):
            self.assertFalse(_admin_bypass_auth_enabled())

    def test_admin_bypass_defaults_to_false_outside_production(self):
        with patch.dict(
            os.environ,
            {
                'RAILWAY_ENVIRONMENT': '',
                'FLASK_ENV': 'development',
                'ADMIN_BYPASS_AUTH': '',
            },
            clear=False,
        ):
            self.assertFalse(_admin_bypass_auth_enabled())

    def test_admin_bypass_does_not_apply_to_non_admin_routes(self):
        with patch.dict(
            os.environ,
            {
                'RAILWAY_ENVIRONMENT': 'production',
                'FLASK_ENV': 'production',
                'ADMIN_BYPASS_AUTH': '',
            },
            clear=False,
        ):
            response = self.client.get('/api/me')
            self.assertEqual(response.status_code, 401)

    def test_admin_routes_require_auth_when_bypass_is_not_explicitly_enabled(self):
        with patch.dict(
            os.environ,
            {
                'RAILWAY_ENVIRONMENT': 'production',
                'FLASK_ENV': 'production',
                'ADMIN_BYPASS_AUTH': '',
            },
            clear=False,
        ):
            response = self.client.get('/api/admin/stats')
            self.assertEqual(response.status_code, 401)

    def test_admin_bypass_only_works_explicitly_outside_production(self):
        with patch.dict(
            os.environ,
            {
                'RAILWAY_ENVIRONMENT': '',
                'FLASK_ENV': 'development',
                'ADMIN_BYPASS_AUTH': 'true',
            },
            clear=False,
        ):
            self.assertTrue(_admin_bypass_auth_enabled())
            response = self.client.get('/api/admin/stats')
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertIn('total_users', payload)

    def test_login_is_rate_limited_when_redis_is_unavailable(self):
        with patch('app._get_redis', side_effect=RuntimeError('redis down')), \
             patch('app._should_fail_closed_rate_limit', return_value=True):
            response = self.client.post(
                '/api/auth/login',
                json={
                    'email': 'fallback@example.com',
                    'password': 'senha123456',
                },
            )
        self.assertEqual(response.status_code, 429)
        self.assertIn('Muitas tentativas', response.get_json()['error'])

    def test_forgot_password_is_rate_limited_when_redis_is_unavailable(self):
        with patch('app._get_redis', side_effect=RuntimeError('redis down')), \
             patch('app._should_fail_closed_rate_limit', return_value=True):
            response = self.client.post(
                '/api/auth/forgot-password',
                json={'email': 'fallback@example.com'},
            )
        self.assertEqual(response.status_code, 429)
        self.assertIn('Muitas tentativas', response.get_json()['error'])


if __name__ == '__main__':
    unittest.main()
