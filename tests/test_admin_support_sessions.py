import unittest
from datetime import date, timedelta

from app import app, db
from auth import make_token
from models import AppConfig, Entry, Gasto, Goal, Subscription, SupportTicket, User


class AdminSupportSessionTestCase(unittest.TestCase):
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
                email='cliente@test.com',
                name='Cliente',
                is_admin=False,
                auth_provider='email',
            )
            user.set_password('12345678')

            internal = User(
                email='minha-conta@test.com',
                name='Minha Conta',
                is_admin=False,
                auth_provider='email',
            )
            internal.set_password('12345678')

            db.session.add_all([admin, user, internal])
            db.session.flush()

            db.session.add(Subscription(user_id=user.id, plan='pro', status='trial'))
            db.session.add(Entry(user_id=user.id, date=date.today(), trip=22.5, valor=78.9))
            db.session.add(Gasto(user_id=user.id, date=date.today(), litros=4.2, valor=25.0, km_odometro=1234))
            db.session.add(Goal(user_id=user.id, meta_dia=100, meta_semana=600))
            db.session.add(SupportTicket(user_id=user.id, subject='Erro no app', status='open'))
            db.session.commit()

            self.admin_id = admin.id
            self.user_id = user.id
            self.internal_id = internal.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _admin_headers(self):
        with app.app_context():
            token = make_token(self.admin_id, is_admin=True)
        return {'Authorization': f'Bearer {token}'}

    def _create_support_session(self, user_id, reason='Chamado de suporte'):
        response = self.client.post(
            '/api/admin/support-sessions',
            json={'user_id': user_id, 'reason': reason},
            headers=self._admin_headers(),
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def test_customer_support_session_is_read_only_and_scoped(self):
        session = self._create_support_session(self.user_id)
        self.assertTrue(session['read_only'])
        self.assertFalse(session['write_allowed'])
        headers = {'Authorization': f"Bearer {session['token']}"}

        snapshot = self.client.get('/api/admin/support-sessions/snapshot', headers=headers)
        self.assertEqual(snapshot.status_code, 200)
        payload = snapshot.get_json()
        self.assertEqual(payload['user']['id'], self.user_id)
        self.assertEqual(payload['stats_30d']['entries_count'], 1)
        self.assertEqual(len(payload['latest_entries']), 1)
        self.assertEqual(len(payload['latest_gastos']), 1)
        self.assertEqual(len(payload['latest_tickets']), 1)

        blocked_write = self.client.post(
            '/api/admin/support-sessions/entries',
            json={'date': date.today().isoformat(), 'trip': 10, 'valor': 50},
            headers=headers,
        )
        self.assertEqual(blocked_write.status_code, 403)

        blocked_admin_route = self.client.get('/api/admin/users', headers=headers)
        self.assertEqual(blocked_admin_route.status_code, 403)

    def test_internal_account_can_be_marked_and_written_through_mirror(self):
        mark = self.client.post(
            f'/api/admin/users/{self.internal_id}/internal-account',
            json={'internal': True},
            headers=self._admin_headers(),
        )
        self.assertEqual(mark.status_code, 200)
        self.assertTrue(mark.get_json()['is_internal_account'])

        detail = self.client.get(
            f'/api/admin/users/{self.internal_id}',
            headers=self._admin_headers(),
        )
        self.assertEqual(detail.status_code, 200)
        self.assertTrue(detail.get_json()['is_internal_account'])

        session = self._create_support_session(self.internal_id, reason='Uso proprio')
        self.assertFalse(session['read_only'])
        self.assertTrue(session['write_allowed'])
        headers = {'Authorization': f"Bearer {session['token']}"}

        goal = self.client.put(
            '/api/admin/support-sessions/goal',
            json={'meta_dia': 150, 'meta_semana': 900},
            headers=headers,
        )
        self.assertEqual(goal.status_code, 200, goal.get_data(as_text=True))
        self.assertEqual(goal.get_json()['goal']['meta_dia'], 150)

        entry = self.client.post(
            '/api/admin/support-sessions/entries',
            json={'date': date.today().isoformat(), 'trip': 33, 'valor': 120, 'note': 'teste interno'},
            headers=headers,
        )
        self.assertEqual(entry.status_code, 201, entry.get_data(as_text=True))

        gasto = self.client.post(
            '/api/admin/support-sessions/gastos',
            json={'date': (date.today() - timedelta(days=1)).isoformat(), 'litros': 5, 'valor': 30, 'km': 5000},
            headers=headers,
        )
        self.assertEqual(gasto.status_code, 201, gasto.get_data(as_text=True))

        with app.app_context():
            self.assertEqual(Entry.query.filter_by(user_id=self.internal_id).count(), 1)
            self.assertEqual(Gasto.query.filter_by(user_id=self.internal_id).count(), 1)
            self.assertEqual(Goal.query.filter_by(user_id=self.internal_id).first().meta_semana, 900)
            stored = db.session.get(AppConfig, 'admin_internal_account_ids')
            self.assertIsNotNone(stored)
            self.assertIn(str(self.internal_id), stored.value)


if __name__ == '__main__':
    unittest.main()
