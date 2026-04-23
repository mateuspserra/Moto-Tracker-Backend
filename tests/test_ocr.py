import io
import unittest
from unittest.mock import patch

from app import app, db
from auth import make_token
from models import User


PNG_BYTES = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?'
    b'\x00\x05\xfe\x02\xfeA\xd9\x8f\xb1\x00\x00\x00\x00IEND\xaeB`\x82'
)


class OcrKmRouteTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        self.client = app.test_client()

        with app.app_context():
            db.drop_all()
            db.create_all()
            user = User(
                email='ocr@test.com',
                name='OCR Test',
                is_admin=False,
                auth_provider='email',
            )
            user.set_password('123456')
            db.session.add(user)
            db.session.commit()
            self.user_id = user.id

    def tearDown(self):
        with app.app_context():
            db.session.remove()
            db.drop_all()

    def _auth_headers(self):
        token = make_token(self.user_id, is_admin=False)
        return {'Authorization': f'Bearer {token}'}

    def test_route_requires_photo(self):
        response = self.client.post(
            '/api/ocr/km',
            data={'mode': 'trip'},
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('photo', response.get_json()['error'])

    def test_route_returns_trip_candidate_from_backend_reader(self):
        with patch('routes.ocr.read_km_from_image_bytes', return_value={
            'found': True,
            'candidate': {
                'value': 88.9,
                'input': '88.9',
                'score': 1.12,
                'text': 'TRIP 889 km',
                'variant': 'top_panel:auto',
                'source': 'paddleocr',
            },
            'text': 'TRIP 889 km CLOCK 7:58',
        }):
            response = self.client.post(
                '/api/ocr/km',
                data={
                    'mode': 'trip',
                    'photo': (io.BytesIO(PNG_BYTES), 'trip.png'),
                },
                content_type='multipart/form-data',
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['found'])
        self.assertEqual(payload['candidate']['input'], '88.9')
        self.assertEqual(payload['candidate']['source'], 'paddleocr')

    def test_route_returns_found_false_when_no_candidate(self):
        with patch('routes.ocr.read_km_from_image_bytes', return_value={
            'found': False,
            'candidate': None,
            'text': 'TRIP KM',
        }):
            response = self.client.post(
                '/api/ocr/km',
                data={
                    'mode': 'trip',
                    'photo': (io.BytesIO(PNG_BYTES), 'trip.png'),
                },
                content_type='multipart/form-data',
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload['found'])
        self.assertIsNone(payload['candidate'])

    def test_route_returns_service_unavailable_when_paddle_missing(self):
        with patch('routes.ocr.read_km_from_image_bytes', side_effect=ImportError('missing')):
            response = self.client.post(
                '/api/ocr/km',
                data={
                    'mode': 'trip',
                    'photo': (io.BytesIO(PNG_BYTES), 'trip.png'),
                },
                content_type='multipart/form-data',
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['error'], 'Servico de OCR indisponivel no momento.')

    def test_route_hides_runtime_error_details(self):
        with patch('routes.ocr.read_km_from_image_bytes', side_effect=RuntimeError('redis://secret-host/internal')):
            response = self.client.post(
                '/api/ocr/km',
                data={
                    'mode': 'trip',
                    'photo': (io.BytesIO(PNG_BYTES), 'trip.png'),
                },
                content_type='multipart/form-data',
                headers=self._auth_headers(),
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['error'], 'Servico de OCR indisponivel no momento.')
        self.assertNotIn('redis://', response.get_json()['error'])

    def test_route_rejects_non_image_mimetype(self):
        response = self.client.post(
            '/api/ocr/km',
            data={
                'mode': 'trip',
                'photo': (io.BytesIO(b'not-an-image'), 'payload.txt', 'text/plain'),
            },
            content_type='multipart/form-data',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()['error'],
            'Tipo de arquivo nao suportado. Envie uma imagem valida.',
        )

    def test_route_rejects_invalid_image_payload(self):
        response = self.client.post(
            '/api/ocr/km',
            data={
                'mode': 'trip',
                'photo': (io.BytesIO(b'not-an-image'), 'trip.png', 'image/png'),
            },
            content_type='multipart/form-data',
            headers=self._auth_headers(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error'], 'Arquivo de imagem invalido.')


if __name__ == '__main__':
    unittest.main()
