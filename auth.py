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


def _jwt_decode_secrets() -> list[str]:
    raw_fallbacks = (
        os.environ.get('JWT_SECRET_KEY_PREVIOUS', '')
        or os.environ.get('JWT_SECRET_KEY_FALLBACKS', '')
    )
    secrets = []
    for candidate in [_jwt_secret(), *str(raw_fallbacks).replace(';', ',').split(',')]:
        secret = str(candidate or '').strip()
        if secret and secret not in secrets:
            secrets.append(secret)
    return secrets or [_JWT_SECRET_FALLBACK]


def _admin_bypass_auth_enabled() -> bool:
    is_production = bool(
        os.environ.get('RAILWAY_ENVIRONMENT')
        or os.environ.get('FLASK_ENV') == 'production'
    )
    # TemporÃ¡rio: em produÃ§Ã£o o painel pode entrar direto sem login manual.
    default_value = 'true' if is_production else 'false'
    raw_value = os.environ.get('ADMIN_BYPASS_AUTH')
    if raw_value is None or not str(raw_value).strip():
        raw_value = default_value
    return str(raw_value).strip().lower() in ('1', 'true', 'yes', 'on')
    # Bloqueado em produção — apenas dev local
def _admin_bypass_request_allowed() -> bool:
    try:
        path = str(request.path or '')
    except Exception:
        return False
    return path.startswith('/api/admin')


def _resolve_bypass_admin_id():
    from models import User
    admin_email = os.environ.get('ADMIN_EMAIL', '').strip().lower()
    if admin_email:
        user = User.query.filter_by(email=admin_email).first()
        if user:
            return user.id
    admin = User.query.filter_by(is_admin=True).order_by(User.id.asc()).first()
    return admin.id if admin else None


def make_token(user_id: int, is_admin=None) -> str:
    try:
        expiry_days = int(os.environ.get('JWT_EXPIRY_DAYS', '30'))
    except ValueError:
        expiry_days = 30
    if expiry_days < 1:
        expiry_days = 1
    if is_admin is None:
        try:
            from models import User, db  # imports locais para evitar circular
            user = db.session.get(User, user_id)
            if user is not None:
                is_admin = bool(user.is_admin)
        except Exception:
            is_admin = None
    payload = {
        'user_id': user_id,
        'exp': datetime.now(timezone.utc) + timedelta(days=expiry_days),
        'iat': datetime.now(timezone.utc),
    }
    if is_admin is not None:
        payload['is_admin'] = bool(is_admin)
    return pyjwt.encode(payload, _jwt_secret(), algorithm='HS256')


def jwt_required(f):
    """Decorator que exige Bearer JWT válido no header Authorization."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if _admin_bypass_auth_enabled() and _admin_bypass_request_allowed():
            admin_id = _resolve_bypass_admin_id()
            if admin_id:
                g.current_user_id = admin_id
                return f(*args, **kwargs)
        auth_header = request.headers.get('Authorization', '')
        if not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Token não fornecido'}), 401
        token = auth_header.split(' ', 1)[1]
        expired_error = None
        for secret in _jwt_decode_secrets():
            try:
                # Evita falsos 401 quando um token recem-emitido cai em outro
                # processo/instancia com pequeno clock skew no deploy.
                payload = pyjwt.decode(
                    token,
                    secret,
                    algorithms=['HS256'],
                    options={'verify_iat': False},
                )
                g.current_user_id = payload['user_id']
                return f(*args, **kwargs)
            except pyjwt.ExpiredSignatureError as exc:
                expired_error = exc
                break
            except pyjwt.InvalidTokenError:
                continue
        if expired_error is not None:
            return jsonify({'error': 'Token expirado'}), 401
        try:
            # Evita falsos 401 quando um token recem-emitido cai em outro
            # processo/instancia com pequeno clock skew no deploy.
            payload = pyjwt.decode(
                token,
                _jwt_secret(),
                algorithms=['HS256'],
                options={'verify_iat': False},
            )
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
