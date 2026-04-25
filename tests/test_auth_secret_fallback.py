import os
import unittest
from unittest.mock import patch

import app as app_module
from app import app, db
from auth import make_token, _admin_bypass_auth_enabled
from models import User


class FakeRedis:
    def __init__(self):
        self.counts = {}
        self.ttls = {}

    def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def expire(self, key, seconds):
        self.ttls[key] = seconds
        return True

    def delete(self, key):
        self.counts.pop(key, None)
        self.ttls.pop(key, None)
        return True


class JwtSecretFallbackTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()
        app_module._LOCAL_RATE_LIMITS.clear()
        app_module._rate_limit_redis_retry_at = 0.0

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
        app_module._LOCAL_RATE_LIMITS.clear()
        app_module._rate_limit_redis_retry_at = 0.0
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_previous_jwt_secret_keeps_old_tokens_valid(self):
        with patch.dict(
            os.environ,
            {
                'JWT_SECRET_KEY': 'previous-secret-key-at-least-32b',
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
                'JWT_SECRET_KEY': 'current-secret-key-at-least-32bx',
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
                'JWT_SECRET_KEY': 'current-secret-key-at-least-32bx',
                'JWT_SECRET_KEY_PREVIOUS': 'previous-secret-key-at-least-32b',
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

    def test_login_uses_local_rate_limit_when_redis_is_unavailable(self):
        with patch('app._get_redis', side_effect=RuntimeError('redis down')), \
             patch('app._should_fail_closed_rate_limit', return_value=True):
            response = self.client.post(
                '/api/auth/login',
                json={
                    'email': 'fallback@example.com',
                    'password': 'senha123456',
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['user']['email'], 'fallback@example.com')

    def test_login_ip_limit_does_not_block_different_accounts_before_subject_limit(self):
        fake_redis = FakeRedis()
        with patch('app._get_redis', return_value=fake_redis):
            for index in range(10):
                response = self.client.post(
                    '/api/auth/login',
                    json={
                        'email': f'other-{index}@example.com',
                        'password': 'senha-errada',
                    },
                    environ_base={'REMOTE_ADDR': '203.0.113.10'},
                )
                self.assertEqual(response.status_code, 401)

            response = self.client.post(
                '/api/auth/login',
                json={
                    'email': 'fallback@example.com',
                    'password': 'senha123456',
                },
                environ_base={'REMOTE_ADDR': '203.0.113.10'},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['user']['email'], 'fallback@example.com')

    def test_login_subject_limit_blocks_wrong_attempts_but_allows_correct_password(self):
        fake_redis = FakeRedis()
        with patch('app._get_redis', return_value=fake_redis):
            with patch.object(User, 'check_password', return_value=False):
                for _ in range(10):
                    response = self.client.post(
                        '/api/auth/login',
                        json={
                            'email': 'fallback@example.com',
                            'password': 'senha-errada',
                        },
                        environ_base={'REMOTE_ADDR': '203.0.113.20'},
                    )
                    self.assertEqual(response.status_code, 401)

            response = self.client.post(
                '/api/auth/login',
                json={
                    'email': 'fallback@example.com',
                    'password': 'senha-errada',
                },
                environ_base={'REMOTE_ADDR': '203.0.113.20'},
            )
            self.assertEqual(response.status_code, 429)

            response = self.client.post(
                '/api/auth/login',
                json={
                    'email': 'fallback@example.com',
                    'password': 'senha123456',
                },
                environ_base={'REMOTE_ADDR': '203.0.113.20'},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['user']['email'], 'fallback@example.com')

    def test_local_rate_limit_blocks_after_threshold_when_redis_is_unavailable(self):
        with app.test_request_context('/api/auth/login', environ_base={'REMOTE_ADDR': '203.0.113.30'}), \
             patch('app._get_redis', side_effect=RuntimeError('redis down')), \
             patch.dict(app_module._RATE_LIMITS, {'login_ip': (2, 300)}, clear=False):
            self.assertTrue(app_module._check_rate_limit('login_ip', fail_closed=True))
            self.assertTrue(app_module._check_rate_limit('login_ip', fail_closed=True))
            self.assertFalse(app_module._check_rate_limit('login_ip', fail_closed=True))

    def test_forgot_password_uses_local_rate_limit_when_redis_is_unavailable(self):
        with patch('app._get_redis', side_effect=RuntimeError('redis down')), \
             patch('app._should_fail_closed_rate_limit', return_value=True), \
             patch('app.send_email', return_value=True):
            response = self.client.post(
                '/api/auth/forgot-password',
                json={'email': 'fallback@example.com'},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['ok'])

    def test_logout_revokes_current_token(self):
        token = make_token(self.user_id, is_admin=False)

        logout_response = self.client.post(
            '/api/auth/logout',
            headers={'Authorization': f'Bearer {token}'},
        )
        self.assertEqual(logout_response.status_code, 200)
        self.assertTrue(logout_response.get_json()['ok'])

        revoked_response = self.client.get(
            '/api/me',
            headers={'Authorization': f'Bearer {token}'},
        )
        self.assertEqual(revoked_response.status_code, 401)
        self.assertIn('revogada', revoked_response.get_json()['error'])

        with app.app_context():
            next_token = make_token(self.user_id, is_admin=False)

        restored_response = self.client.get(
            '/api/me',
            headers={'Authorization': f'Bearer {next_token}'},
        )
        self.assertEqual(restored_response.status_code, 200)

    def test_password_change_rotates_token_and_invalidates_previous_session(self):
        token = make_token(self.user_id, is_admin=False)

        response = self.client.put(
            '/api/me/password',
            headers={'Authorization': f'Bearer {token}'},
            json={
                'old_password': 'senha123456',
                'new_password': 'novaSenha123',
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['ok'])
        self.assertTrue(payload.get('token'))

        old_session_response = self.client.get(
            '/api/me',
            headers={'Authorization': f'Bearer {token}'},
        )
        self.assertEqual(old_session_response.status_code, 401)

        new_session_response = self.client.get(
            '/api/me',
            headers={'Authorization': f'Bearer {payload["token"]}'},
        )
        self.assertEqual(new_session_response.status_code, 200)

        login_response = self.client.post(
            '/api/auth/login',
            json={
                'email': 'fallback@example.com',
                'password': 'novaSenha123',
            },
        )
        self.assertEqual(login_response.status_code, 200)

    def test_impersonation_token_cannot_refresh(self):
        admin_token = make_token(self.admin_user_id, is_admin=True)
        with patch.dict(os.environ, {'ADMIN_ENABLE_IMPERSONATION': 'true'}, clear=False):
            impersonate_response = self.client.post(
                f'/api/admin/users/{self.user_id}/impersonate',
                headers={'Authorization': f'Bearer {admin_token}'},
            )
        self.assertEqual(impersonate_response.status_code, 200)
        impersonation_token = impersonate_response.get_json()['token']

        refresh_response = self.client.post(
            '/api/auth/refresh',
            headers={'Authorization': f'Bearer {impersonation_token}'},
        )
        self.assertEqual(refresh_response.status_code, 403)
        self.assertIn('impersona', refresh_response.get_json()['error'].lower())

    def test_impersonation_token_cannot_change_password(self):
        admin_token = make_token(self.admin_user_id, is_admin=True)
        with patch.dict(os.environ, {'ADMIN_ENABLE_IMPERSONATION': 'true'}, clear=False):
            impersonate_response = self.client.post(
                f'/api/admin/users/{self.user_id}/impersonate',
                headers={'Authorization': f'Bearer {admin_token}'},
            )
        self.assertEqual(impersonate_response.status_code, 200)
        impersonation_token = impersonate_response.get_json()['token']

        response = self.client.put(
            '/api/me/password',
            headers={'Authorization': f'Bearer {impersonation_token}'},
            json={
                'old_password': 'senha123456',
                'new_password': 'outraSenha123',
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn('impersona', response.get_json()['error'].lower())


if __name__ == '__main__':
    unittest.main()
