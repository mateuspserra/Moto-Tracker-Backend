import unittest

from sqlalchemy import text

from app import app, db
from auth import make_token
from models import Subscription, User


class AccountDeletionTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()

        with app.app_context():
            db.create_all()

            user = User(email='delete@example.com', name='Delete User', auth_provider='email')
            user.set_password('senha123456')
            db.session.add(user)
            db.session.flush()
            db.session.add(Subscription(user_id=user.id, plan='free', status='free'))
            db.session.commit()
            self.user_id = user.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _auth_headers(self):
        token = make_token(self.user_id)
        return {'Authorization': f'Bearer {token}'}

    def test_delete_account_requires_correct_password(self):
        response = self.client.delete(
            '/api/me',
            json={'confirmation': 'EXCLUIR', 'password': 'senha-errada'},
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('Senha atual incorreta', response.get_json().get('error', ''))

        with app.app_context():
            self.assertIsNotNone(db.session.get(User, self.user_id))

    def test_delete_account_removes_user_and_related_subscription(self):
        response = self.client.delete(
            '/api/me',
            json={'confirmation': 'EXCLUIR', 'password': 'senha123456'},
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get('ok'))

        with app.app_context():
            self.assertIsNone(db.session.get(User, self.user_id))
            sub = Subscription.query.filter_by(user_id=self.user_id).first()
            self.assertIsNone(sub)

    def test_delete_account_survives_missing_optional_cleanup_table(self):
        with app.app_context():
            db.session.execute(text('DROP TABLE app_config'))
            db.session.commit()

        response = self.client.delete(
            '/api/me',
            json={'confirmation': 'EXCLUIR', 'password': 'senha123456'},
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get('ok'))

        with app.app_context():
            self.assertIsNone(db.session.get(User, self.user_id))


if __name__ == '__main__':
    unittest.main()
