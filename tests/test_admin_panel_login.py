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

    def test_bootstrap_panel_admin_allows_non_email_login(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'mateus@painel'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', 'Mateus2110@'), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            with app.app_context():
                app_module._ensure_panel_admin()
                user = User.query.filter_by(email='mateus@painel').first()
                self.assertIsNotNone(user)
                self.assertTrue(user.is_admin)
                self.assertTrue(user.check_password('Mateus2110@'))

            response = self.client.post(
                '/api/auth/login',
                json={'email': 'mateus@painel', 'password': 'Mateus2110@'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'mateus@painel')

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
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', 'SenhaAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'email': 'admin@example.com', 'password': 'SenhaAdmin123!'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        with app.app_context():
            user = User.query.filter_by(email='admin@example.com').first()
            self.assertTrue(user.check_password('SenhaAdmin123!'))

    def test_panel_admin_login_accepts_admin_email_alias(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'panel@example.com'), \
             patch.object(app_module, 'ADMIN_EMAIL', 'owner@example.com'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', 'SenhaAdmin123!'), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'email': 'owner@example.com', 'password': 'SenhaAdmin123!'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'owner@example.com')

    def test_panel_admin_password_ignores_hidden_env_whitespace(self):
        with patch.object(app_module, 'ADMIN_PANEL_LOGIN', 'mateus@painel.com'), \
             patch.object(app_module, 'ADMIN_PANEL_PASSWORD', " \nMateus2110@\t "), \
             patch.object(app_module, 'ADMIN_PANEL_NAME', 'Painel Admin'):
            response = self.client.post(
                '/api/auth/login',
                json={'email': 'mateus@painel.com', 'password': 'Mateus2110@'},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['user']['is_admin'])
        self.assertEqual(payload['user']['email'], 'mateus@painel.com')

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
