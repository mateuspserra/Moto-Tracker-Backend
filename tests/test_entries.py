"""
Testes de entradas (corridas/dias)
"""
import unittest
import json
from datetime import date
from app import app, db
from models import User, Entry


class EntriesTestCase(unittest.TestCase):
    def setUp(self):
        """Configuração antes de cada teste"""
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()
        
        with app.app_context():
            db.create_all()
            # Criar usuário de teste
            user = User(email='test@example.com', name='Test User')
            user.set_password('senha123456')
            db.session.add(user)
            db.session.commit()
            
            # Fazer login e pegar token
            response = self.client.post('/api/auth/login', 
                json={'email': 'test@example.com', 'password': 'senha123456'})
            self.token = json.loads(response.data)['token']

    def tearDown(self):
        """Limpeza após cada teste"""
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def test_create_entry(self):
        """Teste de criação de entrada"""
        response = self.client.post('/api/entries',
            headers={'Authorization': f'Bearer {self.token}'},
            json={
                'date': str(date.today()),
                'valor': 150.50,
                'trip': 80.5,
                'app': 'iFood'
            })
        self.assertEqual(response.status_code, 201)
        data = json.loads(response.data)
        self.assertEqual(data['valor'], 150.50)
        self.assertEqual(data['trip'], 80.5)

    def test_list_entries(self):
        """Teste de listagem de entradas"""
        # Criar algumas entradas
        for i in range(3):
            self.client.post('/api/entries',
                headers={'Authorization': f'Bearer {self.token}'},
                json={
                    'date': str(date.today()),
                    'valor': 100 + i,
                    'trip': 50 + i,
                    'app': 'iFood'
                })
        
        # Listar
        response = self.client.get('/api/entries',
            headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertGreaterEqual(len(data), 3)

    def test_update_entry(self):
        """Teste de atualização de entrada"""
        # Criar entrada
        create_response = self.client.post('/api/entries',
            headers={'Authorization': f'Bearer {self.token}'},
            json={
                'date': str(date.today()),
                'valor': 100,
                'trip': 50,
                'app': 'iFood'
            })
        entry_id = json.loads(create_response.data)['id']
        
        # Atualizar
        response = self.client.put(f'/api/entries/{entry_id}',
            headers={'Authorization': f'Bearer {self.token}'},
            json={
                'valor': 200,
                'trip': 100
            })
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertEqual(data['valor'], 200)
        self.assertEqual(data['trip'], 100)

    def test_delete_entry(self):
        """Teste de exclusão de entrada"""
        # Criar entrada
        create_response = self.client.post('/api/entries',
            headers={'Authorization': f'Bearer {self.token}'},
            json={
                'date': str(date.today()),
                'valor': 100,
                'trip': 50,
                'app': 'iFood'
            })
        entry_id = json.loads(create_response.data)['id']
        
        # Deletar
        response = self.client.delete(f'/api/entries/{entry_id}',
            headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(response.status_code, 200)
        
        # Verificar que foi deletado
        get_response = self.client.get(f'/api/entries/{entry_id}',
            headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(get_response.status_code, 404)


if __name__ == '__main__':
    unittest.main()
