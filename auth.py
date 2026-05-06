"""
auth.py - Helpers de autenticacao JWT.

Centraliza jwt_required, current_user e make_token para que os blueprints
possam importa-los diretamente, sem o padrao fragil de _inner() ou acesso
via current_app.jwt_required.
"""

import os
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt as pyjwt
from flask import g, jsonify, request

_JWT_SECRET_FALLBACK = "dev-only-jwt-not-for-production-32b"
_TOKEN_VERSION_KEY_PREFIX = "auth_token_version_user_"


def _jwt_secret() -> str:
    return os.environ.get("JWT_SECRET_KEY", _JWT_SECRET_FALLBACK)


def _jwt_decode_secrets() -> list[str]:
    raw_fallbacks = (
        os.environ.get("JWT_SECRET_KEY_PREVIOUS", "")
        or os.environ.get("JWT_SECRET_KEY_FALLBACKS", "")
    )
    secrets = []
    for candidate in [_jwt_secret(), *str(raw_fallbacks).replace(";", ",").split(",")]:
        secret = str(candidate or "").strip()
        if secret and secret not in secrets:
            secrets.append(secret)
    return secrets or [_JWT_SECRET_FALLBACK]


def _admin_bypass_auth_enabled() -> bool:
    raw_value = os.environ.get("ADMIN_BYPASS_AUTH")
    if raw_value is None or not str(raw_value).strip():
        return False

    bypass_requested = str(raw_value).strip().lower() in ("1", "true", "yes", "on")
    if not bypass_requested:
        return False

    is_production = bool(
        os.environ.get("APP_ENV") == "production"
        or os.environ.get("FLASK_ENV") == "production"
    )
    # Bypass administrativo nunca e permitido em producao.
    return not is_production


def _admin_bypass_request_allowed() -> bool:
    try:
        path = str(request.path or "")
    except Exception:
        return False
    return path.startswith("/api/admin")


def _resolve_bypass_admin_id():
    from models import User

    admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    if admin_email:
        user = User.query.filter_by(email=admin_email).first()
        if user:
            return user.id
    admin = User.query.filter_by(is_admin=True).order_by(User.id.asc()).first()
    return admin.id if admin else None


def _token_version_key(user_id: int) -> str:
    return f"{_TOKEN_VERSION_KEY_PREFIX}{int(user_id)}"


def get_user_token_version(user_id: int) -> int:
    from models import AppConfig, db

    if not user_id:
        return 0
    try:
        row = db.session.get(AppConfig, _token_version_key(user_id))
    except Exception:
        return 0
    if row is None:
        return 0
    try:
        return max(int(str(row.value or "0").strip() or "0"), 0)
    except (TypeError, ValueError):
        return 0


def revoke_user_tokens(user_id: int) -> int:
    from models import AppConfig, db

    next_version = get_user_token_version(user_id) + 1
    key = _token_version_key(user_id)
    row = db.session.get(AppConfig, key)
    if row is None:
        row = AppConfig(key=key, value=str(next_version))
        db.session.add(row)
    else:
        row.value = str(next_version)
    return next_version


def _payload_token_version(payload) -> int:
    if not isinstance(payload, dict):
        return 0
    try:
        return max(int(payload.get("token_version", 0) or 0), 0)
    except (TypeError, ValueError):
        return 0


def _payload_is_revoked(payload) -> bool:
    if not isinstance(payload, dict):
        return True
    user_id = payload.get("user_id")
    if not user_id:
        return True
    return _payload_token_version(payload) != get_user_token_version(int(user_id))


def make_token(user_id: int, is_admin=None, *, expires_in=None, extra_claims=None, token_version=None) -> str:
    try:
        expiry_days = int(os.environ.get("JWT_EXPIRY_DAYS", "30"))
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
    if expires_in is None:
        expires_in = timedelta(days=expiry_days)
    if token_version is None:
        token_version = get_user_token_version(user_id)
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user_id,
        "exp": now + expires_in,
        "iat": now,
        "token_version": int(token_version),
    }
    if is_admin is not None:
        payload["is_admin"] = bool(is_admin)
    if extra_claims:
        payload.update(extra_claims)
    return pyjwt.encode(payload, _jwt_secret(), algorithm="HS256")


def jwt_required(f):
    """Decorator que exige Bearer JWT valido no header Authorization."""

    @wraps(f)
    def decorated(*args, **kwargs):
        g.current_token_payload = None
        if _admin_bypass_auth_enabled() and _admin_bypass_request_allowed():
            admin_id = _resolve_bypass_admin_id()
            if admin_id:
                g.current_user_id = admin_id
                g.current_token_payload = {
                    "user_id": admin_id,
                    "is_admin": True,
                    "token_version": get_user_token_version(admin_id),
                    "auth_bypass": True,
                }
                return f(*args, **kwargs)
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"error": "Token nao fornecido"}), 401
        token = auth_header.split(" ", 1)[1]
        expired_error = None
        for secret in _jwt_decode_secrets():
            try:
                # Evita falsos 401 quando um token recem-emitido cai em outro
                # processo/instancia com pequeno clock skew no deploy.
                payload = pyjwt.decode(
                    token,
                    secret,
                    algorithms=["HS256"],
                    options={"verify_iat": False},
                )
                if _payload_is_revoked(payload):
                    return jsonify({"error": "Sessao revogada. Faca login novamente."}), 401
                g.current_user_id = payload["user_id"]
                g.current_token_payload = payload
                return f(*args, **kwargs)
            except pyjwt.ExpiredSignatureError as exc:
                expired_error = exc
                break
            except pyjwt.InvalidTokenError:
                continue
        if expired_error is not None:
            return jsonify({"error": "Token expirado"}), 401
        try:
            # Evita falsos 401 quando um token recem-emitido cai em outro
            # processo/instancia com pequeno clock skew no deploy.
            payload = pyjwt.decode(
                token,
                _jwt_secret(),
                algorithms=["HS256"],
                options={"verify_iat": False},
            )
            if _payload_is_revoked(payload):
                return jsonify({"error": "Sessao revogada. Faca login novamente."}), 401
            g.current_user_id = payload["user_id"]
            g.current_token_payload = payload
        except pyjwt.ExpiredSignatureError:
            return jsonify({"error": "Token expirado"}), 401
        except pyjwt.InvalidTokenError:
            return jsonify({"error": "Token invalido"}), 401
        return f(*args, **kwargs)

    return decorated


def current_user():
    """Retorna o User logado a partir do g.current_user_id."""

    from models import User, db  # imports locais para evitar circular

    uid = getattr(g, "current_user_id", None)
    if uid:
        return db.session.get(User, uid)
    return None


def current_token_payload():
    payload = getattr(g, "current_token_payload", None)
    return payload if isinstance(payload, dict) else {}
