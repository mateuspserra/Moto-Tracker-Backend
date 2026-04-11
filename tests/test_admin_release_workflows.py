import json
import io
import os
import urllib.error
import unittest
from unittest.mock import patch

from app import app, db
from auth import make_token
from models import User
from routes import admin as admin_module


class _DummyResponse:
    def __init__(self, status=204, payload=None):
        self.status = status
        self._payload = payload or {}

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class AdminReleaseWorkflowRoutingTestCase(unittest.TestCase):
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
            admin.set_password('123456')
            db.session.add(admin)
            db.session.commit()
            self.admin_id = admin.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _auth_headers(self):
        token = make_token(self.admin_id, is_admin=True)
        return {'Authorization': f'Bearer {token}'}

    def test_deploy_preview_dispatches_preview_workflow_on_preview_branch(self):
        requests = []

        def fake_urlopen(req, timeout=15):
            requests.append(req)
            return _DummyResponse(status=204)

        with patch.object(admin_module, '_get_github_actions_token', return_value=('token', 'GITHUB_TOKEN')), \
             patch.dict(os.environ, {'GITHUB_REPO': 'owner/repo'}, clear=False), \
             patch('routes.admin.urllib.request.urlopen', side_effect=fake_urlopen):
            response = self.client.post(
                '/api/admin/deploy',
                json={
                    'branch': 'preview',
                    'message': 'Teste preview',
                    'version_bump': 'patch',
                },
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(requests), 1)
        req = requests[0]
        payload = json.loads(req.data.decode())

        self.assertIn('/actions/workflows/eas-preview.yml/dispatches', req.full_url)
        self.assertEqual(payload['ref'], 'preview')
        self.assertEqual(payload['inputs']['action'], 'update')
        self.assertEqual(payload['inputs']['message'], 'Teste preview')

    def test_build_production_dispatches_production_workflow_on_main_branch(self):
        requests = []

        def fake_urlopen(req, timeout=15):
            requests.append(req)
            return _DummyResponse(status=204)

        with patch.object(admin_module, '_get_github_actions_token', return_value=('token', 'GITHUB_TOKEN')), \
             patch.dict(os.environ, {'GITHUB_REPO': 'owner/repo'}, clear=False), \
             patch('routes.admin.urllib.request.urlopen', side_effect=fake_urlopen):
            response = self.client.post(
                '/api/admin/build',
                json={'profile': 'production'},
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(requests), 1)
        req = requests[0]
        payload = json.loads(req.data.decode())

        self.assertIn('/actions/workflows/eas-production.yml/dispatches', req.full_url)
        self.assertEqual(payload['ref'], 'main')
        self.assertEqual(payload['inputs']['action'], 'build')

    def test_build_preview_normalizes_legacy_workflow_name(self):
        requests = []

        def fake_urlopen(req, timeout=15):
            requests.append(req)
            return _DummyResponse(status=204)

        with patch.object(admin_module, '_get_github_actions_token', return_value=('token', 'GITHUB_TOKEN')), \
             patch.dict(
                 os.environ,
                 {
                     'GITHUB_REPO': 'owner/repo',
                     'GITHUB_PREVIEW_WORKFLOW': 'eas-build.yml',
                 },
                 clear=False,
             ), \
             patch('routes.admin.urllib.request.urlopen', side_effect=fake_urlopen):
            response = self.client.post(
                '/api/admin/build',
                json={'profile': 'preview'},
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(requests), 1)
        req = requests[0]
        payload = json.loads(req.data.decode())

        self.assertIn('/actions/workflows/eas-preview.yml/dispatches', req.full_url)
        self.assertEqual(payload['ref'], 'preview')
        self.assertEqual(payload['inputs']['action'], 'build')

    def test_build_production_follows_github_redirect(self):
        requests = []
        redirect_url = 'https://api.github.com/repositories/1170829615/actions/workflows/eas-production.yml/dispatches'

        def fake_urlopen(req, timeout=15):
            requests.append(req.full_url)
            if len(requests) == 1:
                body = json.dumps({'url': redirect_url}).encode()
                raise urllib.error.HTTPError(
                    req.full_url,
                    307,
                    'Moved Permanently',
                    {'Location': redirect_url},
                    io.BytesIO(body),
                )
            return _DummyResponse(status=204)

        with patch.object(admin_module, '_get_github_actions_token', return_value=('token', 'GITHUB_TOKEN')), \
             patch.dict(os.environ, {'GITHUB_REPO': 'owner/repo'}, clear=False), \
             patch('routes.admin.urllib.request.urlopen', side_effect=fake_urlopen):
            response = self.client.post(
                '/api/admin/build',
                json={'profile': 'production'},
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(requests), 2)
        self.assertIn('/repos/owner/repo/actions/workflows/eas-production.yml/dispatches', requests[0])
        self.assertEqual(requests[1], redirect_url)


if __name__ == '__main__':
    unittest.main()
