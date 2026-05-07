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
            user = User(
                email='user@test.com',
                name='User',
                is_admin=False,
                auth_provider='email',
            )
            user.set_password('123456')
            db.session.add(user)
            db.session.commit()
            self.admin_id = admin.id
            self.user_id = user.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _auth_headers(self):
        token = make_token(self.admin_id, is_admin=True)
        return {'Authorization': f'Bearer {token}'}

    def test_deploy_rejects_ota_workflows(self):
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

        self.assertEqual(response.status_code, 410)
        self.assertEqual(len(requests), 0)
        self.assertIn('OTA', response.get_json()['error'])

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

    def test_ops_summary_exposes_release_guardrails(self):
        response = self.client.get(
            '/api/admin/ops-summary',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload['release']['ota_enabled'])
        self.assertEqual(payload['release']['mode'], 'play_store_aab')
        self.assertEqual(
            payload['release']['expected_android_upload_sha1'],
            '34:DD:84:FE:CE:56:E4:A4:42:F9:9B:D1:A7:FE:9C:96:7A:69:99:A9',
        )
        self.assertIn('expected_android_upload_sha256', payload['release'])
        self.assertIn('android_version_code', payload['release'])
        self.assertIn('next_android_version_code', payload['release'])
        self.assertIn('auth', payload['checks'])
        self.assertNotIn('mercado_pago', payload['checks'])
        self.assertIn('google_play', payload['checks'])
        self.assertIn('push', payload['checks'])
        self.assertIn('google_play', payload['subscriptions'])
        self.assertNotIn('mercado_pago', payload['subscriptions'])
        self.assertFalse(payload['security']['impersonation_enabled'])

    def test_impersonation_is_disabled_by_default(self):
        with patch.dict(os.environ, {'ADMIN_ENABLE_IMPERSONATION': ''}, clear=False):
            response = self.client.post(
                f'/api/admin/users/{self.user_id}/impersonate',
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 403)
        self.assertIn('Impersonacao desativada', response.get_json()['error'])


if __name__ == '__main__':
    unittest.main()
