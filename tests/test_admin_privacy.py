import unittest

from app import app, db
from auth import make_token
from models import AdminLog, Subscription, SupportTicket, User, Waitlist


class AdminPrivacyTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()

        with app.app_context():
            db.drop_all()
            db.create_all()

            admin = User(
                email='admin@test.com',
                name='Admin',
                is_admin=True,
                auth_provider='email',
            )
            admin.set_password('12345678')

            user = User(
                email='user@example.com',
                name='Usuario',
                auth_provider='email',
            )
            user.set_password('12345678')

            db.session.add_all([admin, user])
            db.session.flush()

            db.session.add(
                Subscription(
                    user_id=user.id,
                    plan='pro',
                    status='active',
                    mp_subscription_id='sub_123',
                    mp_payer_email='payer@example.com',
                )
            )
            db.session.add(
                Waitlist(
                    name='Lead',
                    email='lead@example.com',
                    platform='iFood',
                    ip='198.51.100.44',
                )
            )
            db.session.add(
                AdminLog(
                    admin_id=admin.id,
                    action='ban',
                    target_id=user.id,
                    detail='Banido: user@example.com',
                    ip='203.0.113.25',
                )
            )
            db.session.add(
                SupportTicket(
                    user_id=user.id,
                    subject='Ajuda no app',
                    status='open',
                    device_info='android-test',
                )
            )
            db.session.commit()
            self.admin_id = admin.id
            self.user_id = user.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _auth_headers(self):
        with app.app_context():
            token = make_token(self.admin_id, is_admin=True)
        return {'Authorization': f'Bearer {token}'}

    def test_admin_user_detail_does_not_expose_payment_provider_fields(self):
        response = self.client.get(
            f'/api/admin/users/{self.user_id}',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertNotIn('mp_email', payload['subscription'])
        self.assertNotIn('mp_id', payload['subscription'])
        self.assertEqual(payload['stats']['tickets'], 1)
        self.assertEqual(payload['stats']['admin_actions'], 1)
        self.assertEqual(payload['latest_ticket']['subject'], 'Ajuda no app')
        self.assertEqual(payload['latest_admin_action']['action'], 'ban')

    def test_admin_users_supports_id_and_admin_filters_with_activity_counts(self):
        response = self.client.get(
            f'/api/admin/users?search={self.user_id}&admin=false',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload['total'], 1)
        self.assertEqual(payload['users'][0]['id'], self.user_id)
        self.assertFalse(payload['users'][0]['is_admin'])
        self.assertEqual(payload['users'][0]['tickets_count'], 1)
        self.assertEqual(payload['users'][0]['admin_actions_count'], 1)

        admin_response = self.client.get(
            '/api/admin/users?admin=true',
            headers=self._auth_headers(),
        )
        self.assertEqual(admin_response.status_code, 200)
        admins = admin_response.get_json()['users']
        self.assertTrue(any(row['id'] == self.admin_id for row in admins))

    def test_admin_waitlist_masks_ip_address(self):
        response = self.client.get(
            '/api/admin/waitlist',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload['entries'][0]['ip'], '198.51.x.x')

    def test_admin_logs_mask_sensitive_fields(self):
        response = self.client.get(
            '/api/admin/logs',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        log = payload['logs'][0]
        self.assertEqual(log['target_email'], 'us***@example.com')
        self.assertEqual(log['ip'], '203.0.x.x')
        self.assertNotIn('user@example.com', log['detail'])
        self.assertIn('us***@example.com', log['detail'])

    def test_admin_exports_mask_sensitive_fields(self):
        users_csv = self.client.get(
            '/api/admin/export/users',
            headers=self._auth_headers(),
        )
        self.assertEqual(users_csv.status_code, 200)
        users_body = users_csv.get_data(as_text=True)
        self.assertNotIn('payer@example.com', users_body)
        self.assertNotIn('pa***@example.com', users_body)
        self.assertNotIn('MP ID', users_body)
        self.assertNotIn('MP Email', users_body)

        logs_csv = self.client.get(
            '/api/admin/export/logs',
            headers=self._auth_headers(),
        )
        self.assertEqual(logs_csv.status_code, 200)
        logs_body = logs_csv.get_data(as_text=True)
        self.assertNotIn('203.0.113.25', logs_body)
        self.assertIn('203.0.x.x', logs_body)
        self.assertNotIn('user@example.com', logs_body)

    def test_trial_discount_alerts_accepts_extended_window(self):
        response = self.client.get(
            '/api/admin/trial-discount-alerts?days=90',
            headers=self._auth_headers(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['days_window'], 90)

        fallback = self.client.get(
            '/api/admin/trial-discount-alerts?days=invalid',
            headers=self._auth_headers(),
        )
        self.assertEqual(fallback.status_code, 200)
        self.assertEqual(fallback.get_json()['days_window'], 30)


if __name__ == '__main__':
    unittest.main()
