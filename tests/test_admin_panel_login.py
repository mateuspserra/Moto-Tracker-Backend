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

        with app.app_context():
            db.drop_all()
            db.create_all()

    def tearDown(self):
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


if __name__ == '__main__':
    unittest.main()
