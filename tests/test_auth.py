"""
Testes de autenticaÃ§Ã£o
"""
import unittest
import json
import app as app_module
from app import app, db


class AuthTestCase(unittest.TestCase):
    def setUp(self):
        """ConfiguraÃ§Ã£o antes de cada teste"""
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()
        app_module._LOCAL_RATE_LIMITS.clear()
        app_module._rate_limit_redis_retry_at = 0.0
        
        with app.app_context():
            db.create_all()

    def tearDown(self):
        """Limpeza apÃ³s cada teste"""
        app_module._LOCAL_RATE_LIMITS.clear()
        app_module._rate_limit_redis_retry_at = 0.0
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_register_success(self):
        """Teste de registro bem-sucedido"""
        response = self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456',
                'name': 'Test User'
            })
        self.assertEqual(response.status_code, 201)
        data = json.loads(response.data)
        self.assertIn('token', data)
        self.assertIn('user', data)
        self.assertEqual(data['user']['email'], 'test@example.com')

    def test_register_duplicate_email(self):
        """Teste de registro com email duplicado"""
        # Primeiro registro
        self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456',
                'name': 'Test User'
            })
        
        # Segundo registro com mesmo email
        response = self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'outrasenha',
                'name': 'Another User'
            })
        self.assertEqual(response.status_code, 409)

    def test_register_invalid_email(self):
        """Teste de registro com email invÃ¡lido"""
        response = self.client.post('/api/auth/register', 
            json={
                'email': 'invalid-email',
                'password': 'senha123456',
                'name': 'Test User'
            })
        self.assertEqual(response.status_code, 400)

    def test_register_short_password(self):
        """Teste de registro com senha curta"""
        response = self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': '123',
                'name': 'Test User'
            })
        self.assertEqual(response.status_code, 400)

    def test_login_success(self):
        """Teste de login bem-sucedido"""
        # Registrar usuÃ¡rio
        self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456',
                'name': 'Test User'
            })
        
        # Login
        response = self.client.post('/api/auth/login', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456'
            })
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertIn('token', data)

    def test_login_wrong_password(self):
        """Teste de login com senha incorreta"""
        # Registrar usuÃ¡rio
        self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456',
                'name': 'Test User'
            })
        
        # Login com senha errada
        response = self.client.post('/api/auth/login', 
            json={
                'email': 'test@example.com',
                'password': 'senhaerrada'
            })
        self.assertEqual(response.status_code, 401)

    def test_login_nonexistent_user(self):
        """Teste de login com usuÃ¡rio inexistente"""
        response = self.client.post('/api/auth/login', 
            json={
                'email': 'naoexiste@example.com',
                'password': 'senha123456'
            })
        self.assertEqual(response.status_code, 401)

    def test_me_without_token(self):
        """Teste de /api/me sem token"""
        response = self.client.get('/api/me')
        self.assertEqual(response.status_code, 401)

    def test_me_with_token(self):
        """Teste de /api/me com token vÃ¡lido"""
        # Registrar e pegar token
        reg_response = self.client.post('/api/auth/register', 
            json={
                'email': 'test@example.com',
                'password': 'senha123456',
                'name': 'Test User'
            })
        token = json.loads(reg_response.data)['token']
        
        # Acessar /api/me
        response = self.client.get('/api/me',
            headers={'Authorization': f'Bearer {token}'})
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertEqual(data['email'], 'test@example.com')


if __name__ == '__main__':
    unittest.main()
