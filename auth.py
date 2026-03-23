"""
auth.py — Helpers de autenticação JWT.

Centraliza jwt_required, current_user e make_token para que os blueprints
possam importá-los diretamente, sem o padrão frágil de _inner() ou acesso
via current_app.jwt_required.
"""

import os
from functools import wraps

import jwt as pyjwt
from flask import g, jsonify, request
from datetime import datetime, timedelta, timezone

_JWT_SECRET_FALLBACK = 'dev-only-jwt-not-for-production'


def _jwt_secret() -> str:
    return os.environ.get('JWT_SECRET_KEY', _JWT_SECRET_FALLBACK)


def make_token(user_id: int) -> str:
    try:
        expiry_days = int(os.environ.get('JWT_EXPIRY_DAYS', '30'))
    except ValueError:
        expiry_days = 30
    if expiry_days < 1:
        expiry_days = 1
    payload = {
        'user_id': user_id,
        'exp': datetime.now(timezone.utc) + timedelta(days=expiry_days),
        'iat': datetime.now(timezone.utc),
    }
    return pyjwt.encode(payload, _jwt_secret(), algorithm='HS256')


def jwt_required(f):
    """Decorator que exige Bearer JWT válido no header Authorization."""
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get('Authorization', '')
        if not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Token não fornecido'}), 401
        token = auth_header.split(' ', 1)[1]
        try:
            payload = pyjwt.decode(token, _jwt_secret(), algorithms=['HS256'])
            g.current_user_id = payload['user_id']
        except pyjwt.ExpiredSignatureError:
            return jsonify({'error': 'Token expirado'}), 401
        except pyjwt.InvalidTokenError:
            return jsonify({'error': 'Token inválido'}), 401
        return f(*args, **kwargs)
    return decorated


def current_user():
    """Retorna o User logado a partir do g.current_user_id (populado por jwt_required)."""
    from models import User, db  # imports locais para evitar circular
    uid = getattr(g, 'current_user_id', None)
    if uid:
        return db.session.get(User, uid)
    return None
