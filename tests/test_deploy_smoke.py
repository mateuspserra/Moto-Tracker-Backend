import os
import unittest

import requests


BASE_URL = (os.environ.get('SMOKE_BASE_URL') or '').rstrip('/')
ADMIN_TOKEN = os.environ.get('SMOKE_ADMIN_TOKEN') or ''


@unittest.skipUnless(BASE_URL, 'SMOKE_BASE_URL não definido')
class DeploySmokeTestCase(unittest.TestCase):
    def test_health(self):
        response = requests.get(f'{BASE_URL}/health', timeout=15)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload.get('status'), 'ok')

    def test_app_status(self):
        response = requests.get(f'{BASE_URL}/api/app/status', timeout=15)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn('maintenance', payload)
        self.assertIn('min_version', payload)

    @unittest.skipUnless(ADMIN_TOKEN, 'SMOKE_ADMIN_TOKEN não definido')
    def test_admin_stats(self):
        response = requests.get(
            f'{BASE_URL}/api/admin/stats',
            headers={'Authorization': f'Bearer {ADMIN_TOKEN}'},
            timeout=15,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn('online_users', payload)
        self.assertIn('offline_users', payload)


if __name__ == '__main__':
    unittest.main()
