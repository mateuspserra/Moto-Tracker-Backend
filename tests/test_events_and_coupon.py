import unittest
from unittest.mock import MagicMock, patch

from app import app
from auth import make_token
from datetime import date, datetime, timezone, timedelta
from types import SimpleNamespace
import routes.admin as admin_routes
import routes.subscription as subscription


class EventsAndCouponTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.auth_headers = {'Authorization': f'Bearer {make_token(1)}'}

    def test_app_events_rate_limited(self):
        with patch('app.current_user', return_value=SimpleNamespace(id=1)):
            with patch('app._check_rate_limit', return_value=False):
                response = self.client.post('/api/app/events', json={'event': 'trial_modal_shown'}, headers=self.auth_headers)
        self.assertEqual(response.status_code, 429)
        payload = response.get_json()
        self.assertIn('error', payload)

    def test_validate_coupon_invalid_returns_400(self):
        mock_query = MagicMock()
        mock_query.filter_by.return_value.first.return_value = None
        with app.app_context():
            with patch('routes.subscription.current_user', return_value=SimpleNamespace(id=1)):
                with patch('routes.subscription.Coupon.query', mock_query):
                    response = self.client.post('/api/subscription/validate-coupon', json={'code': 'INVALIDO'}, headers=self.auth_headers)
        self.assertEqual(response.status_code, 400)
        payload = response.get_json()
        self.assertEqual(payload.get('error'), 'Cupom inválido ou inativo')

    def test_subscription_base_datetime_handles_date_input(self):
        frozen_now = datetime(2026, 3, 20, 12, 0, tzinfo=timezone.utc)
        future_date = date(2026, 3, 21)
        with patch('routes.subscription._utc_now', return_value=frozen_now):
            base = subscription._get_subscription_base_datetime(future_date)
        self.assertEqual(base, datetime(2026, 3, 21, 0, 0, tzinfo=timezone.utc))

    def test_process_payment_approved_accepts_date_expiry_without_type_error(self):
        class DummyResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {
                    'status': 'approved',
                    'payment_method_id': 'pix',
                    'external_reference': '1',
                    'payer': {'email': 'u@test.com'},
                    'transaction_amount': 12.9,
                }

        fake_sub = SimpleNamespace(
            plan='pro',
            status='trial',
            expiry_date=date.today(),
            last_payment_date=None,
            mp_payer_email='',
        )
        with app.app_context():
            with patch('routes.subscription.requests.get', return_value=DummyResponse()):
                with patch('routes.subscription.db.session.get', return_value=SimpleNamespace(id=1)):
                    with patch('routes.subscription.get_or_create_subscription', return_value=fake_sub):
                        with patch('routes.subscription._utc_now', return_value=datetime.now(timezone.utc) + timedelta(minutes=1)):
                            with patch('routes.subscription.db.session.commit') as commit_mock:
                                subscription._process_payment('123')
                                commit_mock.assert_called_once()
        self.assertEqual(fake_sub.status, 'active')
        self.assertEqual(fake_sub.plan, 'pro')
        self.assertIsNotNone(fake_sub.expiry_date)

    def test_admin_user_activity_returns_200(self):
        def build_query(results):
            query = MagicMock()
            query.filter_by.return_value.order_by.return_value.limit.return_value.all.return_value = results
            return query

        admin_user = SimpleNamespace(id=1, is_admin=True, email='admin@test.com')
        target_user = SimpleNamespace(id=5, email='user@test.com', name='Usuário Teste')

        def session_get(model, identifier):
            if identifier == 5:
                return target_user
            if identifier == 1:
                return admin_user
            return None

        with app.app_context():
            with patch('routes.admin.current_user', return_value=admin_user):
                with patch('routes.admin.db.session.get', side_effect=session_get):
                    with patch.object(admin_routes.Entry, 'query', build_query([])):
                        with patch.object(admin_routes.Gasto, 'query', build_query([])):
                            with patch.object(admin_routes.MaintenanceLog, 'query', build_query([])):
                                with patch.object(admin_routes.SupportTicket, 'query', build_query([])):
                                    with patch.object(admin_routes.AdminLog, 'query', build_query([])):
                                        response = self.client.get('/api/admin/users/5/activity', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get('ok'))
        self.assertEqual(payload.get('user', {}).get('id'), 5)
        self.assertEqual(payload.get('timeline'), [])


if __name__ == '__main__':
    unittest.main()
