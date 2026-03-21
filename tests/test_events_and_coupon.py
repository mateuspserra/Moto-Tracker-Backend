import unittest
from unittest.mock import MagicMock, patch

from app import app


class EventsAndCouponTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_app_events_rate_limited(self):
        with patch('app._check_rate_limit', return_value=False):
            response = self.client.post('/api/app/events', json={'event': 'trial_modal_shown'})
        self.assertEqual(response.status_code, 429)
        payload = response.get_json()
        self.assertIn('error', payload)

    def test_validate_coupon_invalid_returns_400(self):
        mock_query = MagicMock()
        mock_query.filter_by.return_value.first.return_value = None
        with patch('routes.subscription._get_user_from_request', return_value=(object(), None)):
            with patch('routes.subscription.Coupon.query', mock_query):
                response = self.client.post('/api/subscription/validate-coupon', json={'code': 'INVALIDO'})
        self.assertEqual(response.status_code, 400)
        payload = response.get_json()
        self.assertEqual(payload.get('error'), 'Cupom inválido ou inativo')


if __name__ == '__main__':
    unittest.main()
