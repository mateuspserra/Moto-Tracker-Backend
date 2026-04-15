"""
Testes de assinaturas e planos
"""
import unittest
import json
from datetime import datetime, timezone, timedelta
from app import app, db
from models import User, Subscription


class SubscriptionsTestCase(unittest.TestCase):
    def setUp(self):
        """Configuração antes de cada teste"""
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()
        
        with app.app_context():
            db.create_all()

    def tearDown(self):
        """Limpeza após cada teste"""
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_new_user_gets_trial(self):
        """Teste de novo usuário recebe trial"""
        response = self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456',
                'name': 'Test User',
                'device_id': 'test-device-123'
            })
        self.assertEqual(response.status_code, 201)
        data = json.loads(response.data)
        self.assertEqual(data['subscription']['status'], 'trial')
        self.assertEqual(data['subscription']['plan'], 'pro')

    def test_same_device_no_trial(self):
        """Teste de mesmo dispositivo não recebe trial novamente"""
        device_id = 'test-device-123'
        
        # Primeiro usuário
        self.client.post('/api/auth/register', 
            json={
                'email': 'user1@example.com',
                'password': 'senha123456',
                'name': 'User 1',
                'device_id': device_id
            })
        
        # Segundo usuário no mesmo dispositivo
        response = self.client.post('/api/auth/register', 
            json={
                'email': 'user2@example.com',
                'password': 'senha123456',
                'name': 'User 2',
                'device_id': device_id
            })
        
        data = json.loads(response.data)
        self.assertEqual(data['subscription']['status'], 'free')
        self.assertEqual(data['subscription']['plan'], 'free')

    def test_missing_device_id_does_not_get_trial(self):
        """Sem device_id estavel nao deve receber trial"""
        response = self.client.post('/api/auth/register',
            json={
                'email': 'sem-device@example.com',
                'password': 'senha123456',
                'name': 'Sem Device',
                'device_id': ''
            })

        self.assertEqual(response.status_code, 201)
        data = json.loads(response.data)
        self.assertEqual(data['subscription']['status'], 'free')
        self.assertEqual(data['subscription']['plan'], 'free')

    def test_admin_gets_lifetime(self):
        """Teste de admin recebe lifetime"""
        from unittest.mock import patch

        with patch('app.ADMIN_EMAIL', 'admin@example.com'):
            response = self.client.post('/api/auth/register', 
                json={
                    'email': 'admin@example.com',
                    'password': 'senha123456',
                    'name': 'Admin User'
                })
        
        data = json.loads(response.data)
        self.assertEqual(data['subscription']['status'], 'lifetime')
        self.assertEqual(data['subscription']['plan'], 'pro')
        self.assertTrue(data['user']['is_admin'])

    def test_subscription_to_dict(self):
        """Teste de serialização de subscription"""
        with app.app_context():
            user = User(email='test@example.com', name='Test')
            user.set_password('senha123456')
            db.session.add(user)
            db.session.flush()
            
            sub = Subscription(
                user_id=user.id,
                plan='pro',
                status='trial',
                expiry_date=datetime.now(timezone.utc) + timedelta(days=7)
            )
            db.session.add(sub)
            db.session.commit()
            
            sub_dict = sub.to_dict()
            self.assertEqual(sub_dict['plan'], 'pro')
            self.assertEqual(sub_dict['status'], 'trial')
            self.assertIn('expires_at', sub_dict)
            self.assertIsNone(sub_dict['mp_subscription_id'])
            self.assertIsNone(sub_dict['billing_provider'])
            self.assertIsNone(sub_dict['billing_product_id'])
            self.assertFalse(sub_dict['billing_auto_renewing'])


if __name__ == '__main__':
    unittest.main()
