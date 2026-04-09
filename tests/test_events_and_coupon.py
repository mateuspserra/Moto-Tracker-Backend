import os
import unittest
from unittest.mock import MagicMock, patch

from app import app, db
from auth import make_token
from datetime import date, datetime, timezone, timedelta
from models import User
from types import SimpleNamespace
import routes.admin as admin_routes
import routes.support as support_routes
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

    def test_github_actions_token_helper_accepts_fallback_names(self):
        with patch.dict(
            os.environ,
            {
                'GITHUB_ACTIONS_TOKEN': '',
                'GITHUB_TOKEN': 'token-from-github-token',
                'GITHUB_PAT': 'token-from-pat',
            },
            clear=False,
        ):
            token, source = admin_routes._get_github_actions_token()
        self.assertEqual(token, 'token-from-github-token')
        self.assertEqual(source, 'GITHUB_TOKEN')

    def test_github_actions_token_helper_prefers_primary_env(self):
        with patch.dict(
            os.environ,
            {
                'GITHUB_ACTIONS_TOKEN': 'token-from-actions',
                'GITHUB_TOKEN': 'token-from-github-token',
                'GITHUB_PAT': 'token-from-pat',
            },
            clear=False,
        ):
            token, source = admin_routes._get_github_actions_token()
        self.assertEqual(token, 'token-from-actions')
        self.assertEqual(source, 'GITHUB_ACTIONS_TOKEN')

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

    def test_cancel_subscription_rejects_one_time_payment_reference(self):
        fake_sub = SimpleNamespace(
            plan='pro',
            status='active',
            mp_subscription_id='123456789',
        )

        with app.app_context():
            with patch('routes.subscription.current_user', return_value=SimpleNamespace(id=1)):
                with patch('routes.subscription.get_or_create_subscription', return_value=fake_sub):
                    response = self.client.post('/api/subscription/cancel', headers=self.auth_headers)

        self.assertEqual(response.status_code, 400)
        payload = response.get_json()
        self.assertIn('renovaÃ§Ã£o automÃ¡tica', payload.get('error', ''))

    def test_cancel_subscription_cancels_recurring_preapproval(self):
        class DummyResponse:
            def raise_for_status(self):
                return None

        fake_sub = SimpleNamespace(
            plan='pro',
            status='active',
            mp_subscription_id='2c938084726fca480172750000000000',
        )

        with app.app_context():
            with patch('routes.subscription.current_user', return_value=SimpleNamespace(id=1)):
                with patch('routes.subscription.get_or_create_subscription', return_value=fake_sub):
                    with patch('routes.subscription.mp_access_token', return_value='token-ok'):
                        with patch('routes.subscription.requests.patch', return_value=DummyResponse()):
                            with patch('routes.subscription.db.session.commit') as commit_mock:
                                response = self.client.post('/api/subscription/cancel', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_sub.status, 'cancelled')
        commit_mock.assert_called_once()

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

    def test_admin_stats_includes_support_counts(self):
        admin_user = SimpleNamespace(id=1, is_admin=True, email='admin@test.com')

        user_query = MagicMock()
        user_query.count.return_value = 10
        user_query.filter.return_value.count.side_effect = [2, 1, 7]

        subscription_query = MagicMock()
        subscription_query.filter.return_value.count.return_value = 3

        def subscription_filter_by_side_effect(**kwargs):
            mapping = {
                ('trial',): 2,
                ('expired',): 1,
                ('banned',): 0,
            }
            key = tuple(kwargs.values())
            query = MagicMock()
            query.count.return_value = mapping.get(key, 0)
            return query

        subscription_query.filter_by.side_effect = subscription_filter_by_side_effect

        support_query = MagicMock()

        def support_filter_by_side_effect(**kwargs):
            mapping = {
                ('open',): 4,
                ('replied',): 3,
            }
            key = tuple(kwargs.values())
            query = MagicMock()
            query.count.return_value = mapping.get(key, 0)
            return query

        support_query.filter_by.side_effect = support_filter_by_side_effect

        app_config_query = MagicMock()
        app_config_query.filter.return_value.all.return_value = []

        with app.app_context():
            with patch('routes.admin.current_user', return_value=admin_user):
                with patch.object(admin_routes.User, 'query', user_query):
                    with patch.object(admin_routes.Subscription, 'query', subscription_query):
                        with patch.object(admin_routes.SupportTicket, 'query', support_query):
                            with patch.object(admin_routes.AppConfig, 'query', app_config_query):
                                with patch('routes.admin._HAS_WAITLIST', False):
                                    with patch('routes.admin._get_config', return_value='300'):
                                        response = self.client.get('/api/admin/stats', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload.get('support_open_tickets'), 4)
        self.assertEqual(payload.get('support_replied_tickets'), 3)
        self.assertEqual(payload.get('support_active_tickets'), 7)

    def test_admin_stats_survives_optional_support_metrics_failure(self):
        admin_user = SimpleNamespace(id=1, is_admin=True, email='admin@test.com')

        user_query = MagicMock()
        user_query.count.return_value = 10
        user_query.filter.return_value.count.side_effect = [2, 1]

        subscription_query = MagicMock()
        subscription_query.filter.return_value.count.return_value = 3

        def subscription_filter_by_side_effect(**kwargs):
            mapping = {
                ('trial',): 2,
                ('expired',): 1,
                ('banned',): 0,
                ('pro', 'active'): 1,
            }
            key = tuple(kwargs.values())
            query = MagicMock()
            query.count.return_value = mapping.get(key, 0)
            return query

        subscription_query.filter_by.side_effect = subscription_filter_by_side_effect

        support_query = MagicMock()
        support_query.filter_by.side_effect = Exception(
            'relation "support_tickets" does not exist'
        )

        app_config_query = MagicMock()
        app_config_query.filter.return_value.all.return_value = []

        with app.app_context():
            with patch('routes.admin.current_user', return_value=admin_user):
                with patch.object(admin_routes.User, 'query', user_query):
                    with patch.object(admin_routes.Subscription, 'query', subscription_query):
                        with patch.object(admin_routes.SupportTicket, 'query', support_query):
                            with patch.object(admin_routes.AppConfig, 'query', app_config_query):
                                with patch('routes.admin._HAS_WAITLIST', False):
                                    with patch('routes.admin._get_config', return_value='300'):
                                        response = self.client.get('/api/admin/stats', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload.get('support_open_tickets'), 0)
        self.assertEqual(payload.get('support_replied_tickets'), 0)
        self.assertEqual(payload.get('support_active_tickets'), 0)
        self.assertEqual(payload.get('pro_users'), 3)

    def test_support_ticket_detail_returns_messages_and_identity(self):
        fake_ticket = MagicMock()
        fake_ticket.to_dict.return_value = {
            'id': 9,
            'user_id': 5,
            'user_name': 'Mateus',
            'public_id': 'MT-00005',
            'user_email': 'mateus@test.com',
            'subject': 'Ajuda',
            'status': 'open',
        }
        older_message = SimpleNamespace(
            id=1,
            sender='user',
            message='Primeira mensagem',
            created_at=datetime(2026, 3, 20, 9, 0, tzinfo=timezone.utc),
            to_dict=lambda: {'id': 1, 'sender': 'user', 'message': 'Primeira mensagem'},
        )
        newer_message = SimpleNamespace(
            id=2,
            sender='admin',
            message='Resposta',
            created_at=datetime(2026, 3, 20, 10, 0, tzinfo=timezone.utc),
            to_dict=lambda: {'id': 2, 'sender': 'admin', 'message': 'Resposta'},
        )
        fake_ticket.messages = [newer_message, older_message]

        with app.app_context():
            with patch('routes.support.current_user', return_value=SimpleNamespace(id=5)):
                with patch.object(support_routes.SupportTicket, 'query') as ticket_query:
                    ticket_query.filter_by.return_value.first.return_value = fake_ticket
                    response = self.client.get('/api/support/tickets/9', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get('ok'))
        self.assertEqual(payload.get('ticket', {}).get('public_id'), 'MT-00005')
        self.assertEqual([item.get('id') for item in payload.get('ticket', {}).get('messages', [])], [1, 2])

    def test_admin_ticket_detail_returns_user_identification(self):
        fake_ticket = MagicMock()
        fake_ticket.to_dict.return_value = {
            'id': 11,
            'user_id': 6,
            'user_name': 'Usuário Teste',
            'public_id': 'MT-00006',
            'user_email': 'user@test.com',
            'subject': 'Pagamento',
            'status': 'replied',
        }
        fake_ticket.messages = [
            SimpleNamespace(
                id=4,
                sender='user',
                message='Oi',
                created_at=datetime(2026, 3, 20, 11, 0, tzinfo=timezone.utc),
                to_dict=lambda: {'id': 4, 'sender': 'user', 'message': 'Oi'},
            )
        ]

        with app.app_context():
            with patch('routes.admin.current_user', return_value=SimpleNamespace(id=1, is_admin=True, email='admin@test.com')):
                with patch('routes.admin.db.session.get', return_value=fake_ticket):
                    response = self.client.get('/api/admin/tickets/11', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload.get('ok'))
        self.assertEqual(payload.get('ticket', {}).get('user_name'), 'Usuário Teste')
        self.assertEqual(payload.get('ticket', {}).get('user_email'), 'user@test.com')
 
 
class AdminGrowthRouteTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()
        self.auth_headers = {'Authorization': f'Bearer {make_token(1, is_admin=True)}'}

        with app.app_context():
            db.drop_all()
            db.create_all()

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_admin_growth_returns_grouped_daily_series(self):
        today = date.today()

        with app.app_context():
            db.session.add_all([
                User(
                    email='growth-1@test.com',
                    name='Growth 1',
                    created_at=datetime(today.year, today.month, today.day, 10, 0, 0) - timedelta(days=2),
                ),
                User(
                    email='growth-2@test.com',
                    name='Growth 2',
                    created_at=datetime(today.year, today.month, today.day, 15, 30, 0) - timedelta(days=2),
                ),
                User(
                    email='growth-3@test.com',
                    name='Growth 3',
                    created_at=datetime(today.year, today.month, today.day, 9, 15, 0),
                ),
            ])
            db.session.commit()

            with patch('routes.admin.current_user', return_value=SimpleNamespace(id=1, is_admin=True, email='admin@test.com')):
                response = self.client.get('/api/admin/growth?days=3', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload), 3)

        counts_by_day = {item['date']: item['count'] for item in payload}
        self.assertEqual(counts_by_day[(today - timedelta(days=2)).isoformat()], 2)
        self.assertEqual(counts_by_day[(today - timedelta(days=1)).isoformat()], 0)
        self.assertEqual(counts_by_day[today.isoformat()], 1)

    def test_admin_growth_defaults_when_days_is_invalid(self):
        with app.app_context():
            with patch('routes.admin.current_user', return_value=SimpleNamespace(id=1, is_admin=True, email='admin@test.com')):
                response = self.client.get('/api/admin/growth?days=abc', headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload), 30)


if __name__ == '__main__':
    unittest.main()
