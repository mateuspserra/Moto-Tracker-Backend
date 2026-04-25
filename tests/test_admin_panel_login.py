import unittest
from unittest.mock import patch

import app as app_module
from app import app, db
from models import User


class AdminPanelLoginTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()
        app_module._LOCAL_RATE_LIMITS.clear()
        app_module._rate_limit_redis_retry_at = 0.0

        with app.app_context():
            db.drop_all()
            db.create_all()

    def tearDown(self):
        app_module._LOCAL_RATE_LIMITS.clear()
        app_module._rate_limit_redis_retry_at = 0.0
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_panel_admin_login_accepts_access_key_without_email(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'mateus@painel'), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', 'ChaveAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            with app.app_context():
                app_module._ensure_panel_admin()
                user = User.query.filter_by(email='mateus@painel').first()
                self.assertIsNotNone(user)
                self.assertTrue(user.is_admin)
                self.assertTrue(user.check_password('ChaveAdmin123!'))

            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'ChaveAdmin123!'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'mateus@painel')

    def test_panel_admin_email_password_login_is_rejected(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'mateus@painel.com'), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', 'ChaveAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            with app.app_context():
                app_module._ensure_panel_admin()

            response = self.client.post(
                '/api/auth/login',
                json={'email': 'mateus@painel.com', 'password': 'ChaveAdmin123!'},
            )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()['error'], 'Email ou senha incorretos')

    def test_panel_admin_access_key_works_without_configured_email(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', ''), \
             patch.object(app_module, 'ADMIN_EMAIL', ''), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', 'ChaveAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'ChaveAdmin123!'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'panel-admin@mototracker.local')

    def test_panel_admin_login_repairs_invalid_password_hash(self):
        with app.app_context():
            user = User(
                email='admin@example.com',
                name='Admin',
                is_admin=True,
                auth_provider='email',
                password_hash='invalid-hash',
            )
            db.session.add(user)
            db.session.commit()

        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'admin@example.com'), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', 'SenhaAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'SenhaAdmin123!'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        with app.app_context():
            user = User.query.filter_by(email='admin@example.com').first()
            self.assertTrue(user.check_password('SenhaAdmin123!'))

    def test_panel_admin_access_key_uses_primary_panel_login(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'panel@example.com'), \
             patch.object(app_module, 'ADMIN_EMAIL', 'owner@example.com'), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', 'SenhaAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'SenhaAdmin123!'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'panel@example.com')

    def test_legacy_panel_password_env_still_works_and_strips_whitespace(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'mateus@painel.com'), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', ''), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', " \nMateus2110@\t "), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'Mateus2110@'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'mateus@painel.com')

    def test_access_key_can_match_existing_admin_password_when_env_key_is_missing(self):
        with app.app_context():
            user = User(
                email='existing-admin@example.com',
                name='Existing Admin',
                is_admin=True,
                auth_provider='email',
            )
            user.set_password('Mateus1410@')
            db.session.add(user)
            db.session.commit()

        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', ''), \
             patch.object(app_module, 'ADMIN_EMAIL', ''), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', ''), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'Mateus1410@'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'existing-admin@example.com')

    def test_existing_admin_password_fallback_does_not_depend_on_subscription_lookup(self):
        with app.app_context():
            user = User(
                email='legacy-admin@example.com',
                name='Legacy Admin',
                is_admin=True,
                auth_provider='email',
            )
            user.set_password('Mateus1410@')
            db.session.add(user)
            db.session.commit()

        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', ''), \
             patch.object(app_module, 'ADMIN_EMAIL', ''), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', ''), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''), \
             patch.object(app_module, '_ensure_response_subscription', side_effect=RuntimeError('legacy schema')):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'Mateus1410@'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['subscription']['plan'], 'pro')
        self.assertEqual(payload['subscription']['status'], 'lifetime')

    def test_configured_admin_email_can_be_promoted_by_existing_password_without_env_key(self):
        with app.app_context():
            user = User(
                email='owner@example.com',
                name='Owner',
                is_admin=False,
                auth_provider='email',
            )
            user.set_password('Mateus1410@')
            db.session.add(user)
            db.session.commit()

        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', ''), \
             patch.object(app_module, 'ADMIN_EMAIL', 'owner@example.com'), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', ''), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'Mateus1410@'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        with app.app_context():
            user = User.query.filter_by(email='owner@example.com').first()
            self.assertTrue(user.is_admin)

    def test_missing_panel_key_does_not_bootstrap_admin_from_arbitrary_key(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', ''), \
             patch.object(app_module, 'ADMIN_EMAIL', ''), \
             patch.object(app_module, 'ADMIN_PANEL_ACCESS_KEY', ''), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', ''):
            response = self.client.post(
                '/api/auth/login',
                json={'access_key': 'Mateus1410@'},
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['error'], 'Painel administrativo nao configurado.')

    def test_regular_login_with_invalid_password_hash_returns_401_not_500(self):
        with app.app_context():
            user = User(
                email='broken@example.com',
                name='Broken User',
                auth_provider='email',
                password_hash='invalid-hash',
            )
            db.session.add(user)
            db.session.commit()

        response = self.client.post(
            '/api/auth/login',
            json={'email': 'broken@example.com', 'password': 'senha123456'},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()['error'], 'Email ou senha incorretos')

    def test_user_response_falls_back_when_subscription_lookup_fails(self):
        with app.app_context():
            user = User(email='fallback-sub@example.com', name='Fallback Sub')
            user.set_password('senha123456')
            db.session.add(user)
            db.session.commit()

            with patch('models.Subscription.query') as query_mock:
                query_mock.filter_by.side_effect = RuntimeError('subscription query failed')
                payload = app_module.user_response(user)

        self.assertEqual(payload['user']['email'], 'fallback-sub@example.com')
        self.assertEqual(payload['subscription']['plan'], 'free')
        self.assertEqual(payload['subscription']['status'], 'free')


if __name__ == '__main__':
    unittest.main()
