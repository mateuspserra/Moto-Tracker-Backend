"""
app.py — Moto Tracker API (backend para app Android)
Autenticação via JWT. Sem sessão web, sem templates.
"""

import os
from flask import Flask, jsonify, request
from flask_cors import CORS
from models import db, User, Waitlist
from celery import Celery, Task
from sqlalchemy.exc import IntegrityError
from sqlalchemy import text
from threading import Lock
from werkzeug.exceptions import HTTPException

# Inicializar Sentry para monitoramento de erros de forma fail-safe.
_SENTRY_AVAILABLE = False
try:
    from sentry_config import init_sentry
except Exception:
    init_sentry = None

def celery_init_app(app: Flask) -> Celery:
    class FlaskTask(Task):
        def __call__(self, *args: object, **kwargs: object) -> object:
            with app.app_context():
                return self.run(*args, **kwargs)

    celery_app = Celery(app.name, task_cls=FlaskTask)
    celery_app.config_from_object(app.config["CELERY"])
    celery_app.set_default()
    app.extensions["celery"] = celery_app
    return celery_app

app = Flask(__name__)

# Inicializar Sentry
if init_sentry:
    try:
        init_sentry(app)
        _SENTRY_AVAILABLE = bool(os.environ.get('SENTRY_DSN', '').strip())
    except Exception as exc:
        app.logger.exception('[SENTRY] Falha ao inicializar: %s', exc)

_PROCESS_ROLE = (os.environ.get('APP_PROCESS_ROLE') or 'web').strip().lower()
_IS_WORKER_PROCESS = _PROCESS_ROLE == 'worker'
_IS_PRODUCTION = bool(
    os.environ.get('RAILWAY_ENVIRONMENT')
    or os.environ.get('FLASK_ENV') == 'production'
)
_INLINE_BACKGROUND_JOBS = os.environ.get('INLINE_BACKGROUND_JOBS', '').lower() == 'true'
_INLINE_EXPIRY_SWEEP = os.environ.get('INLINE_EXPIRY_SWEEP', '').lower() == 'true'
_EXPIRY_SWEEP_INTERVAL_SECONDS = int(os.environ.get('EXPIRY_SWEEP_INTERVAL_SECONDS', '3600'))
_inline_expiry_lock = Lock()

# ── Chaves obrigatórias — o servidor não sobe sem elas em produção ─────────────
_SECRET_KEY = os.environ.get('SECRET_KEY')
_JWT_SECRET = os.environ.get('JWT_SECRET_KEY')

if not _SECRET_KEY or _SECRET_KEY == 'troque-esta-chave-em-producao':
    if _IS_PRODUCTION and not _IS_WORKER_PROCESS:
        raise RuntimeError(
            "ERRO CRÍTICO: SECRET_KEY não definida ou usando valor padrão inseguro. "
            "Defina a variável de ambiente SECRET_KEY no ambiente de deploy antes de publicar."
        )
    _SECRET_KEY = 'dev-only-secret-not-for-production-32b'

if not _JWT_SECRET or _JWT_SECRET == 'jwt-troque-em-producao':
    if _IS_PRODUCTION and not _IS_WORKER_PROCESS:
        raise RuntimeError(
            "ERRO CRÍTICO: JWT_SECRET_KEY não definida ou usando valor padrão inseguro. "
            "Defina a variável de ambiente JWT_SECRET_KEY no ambiente de deploy antes de publicar."
        )
    _JWT_SECRET = 'dev-only-jwt-not-for-production-32b'

app.secret_key = _SECRET_KEY

# ── CORS ─────────────────────────────────────────────────────────────────────
# Origens permitidas: admin panel Vercel + app Android (capacitor/expo)
# Para adicionar uma nova origem, inclua na lista abaixo.
_CORS_ORIGINS = [
    "https://mototrackeradminpanel.vercel.app",  # admin panel
    "https://waitlistmototracker.vercel.app",  # site da waitlist
    "capacitor://localhost",       # Android Capacitor
    "http://localhost",            # Expo dev client
    "http://localhost:8081",       # Metro bundler
    "http://localhost:19006",      # Expo web
    "http://10.0.2.2:8081",       # Android emulator
]

CORS(app,
     resources={r"/api/*": {"origins": _CORS_ORIGINS}},
     supports_credentials=False,
     allow_headers=["Content-Type", "Authorization"],
     methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])


def _wants_json_error() -> bool:
    path = str(request.path or '')
    return path.startswith('/api/') or path in {'/health', '/readiness'}


@app.errorhandler(HTTPException)
def handle_http_error(exc):
    if _wants_json_error():
        return jsonify({'error': exc.description or exc.name}), exc.code
    return exc


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    if app.config.get('TESTING'):
        raise exc
    db.session.rollback()
    app.logger.exception('[api] erro inesperado path=%s method=%s', request.path, request.method)
    return jsonify({'error': 'Erro no servidor. Tente novamente em instantes.'}), 500

# ── Proxy fix (Railway / reverse proxy) ───────────────────────────────────────
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# ── Banco de dados ─────────────────────────────────────────────────────────────
DATABASE_URL = os.environ.get('DATABASE_URL', 'sqlite:///dev.db')
try:
    import psycopg  # noqa (psycopg3)
    _pg_driver = 'postgresql+psycopg'
except ImportError:
    _pg_driver = 'postgresql+psycopg2'

if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', f'{_pg_driver}://', 1)
elif DATABASE_URL.startswith('postgresql://'):
    DATABASE_URL = DATABASE_URL.replace('postgresql://', f'{_pg_driver}://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

app.config.from_mapping(
    CELERY=dict(
        broker_url=os.environ.get('REDIS_URL', 'redis://localhost:6379/0'),
        result_backend=os.environ.get('REDIS_URL', 'redis://localhost:6379/0'),
        task_ignore_result=True,
    ),
)
db.init_app(app)

_ALLOW_AUTO_CREATE_ALL = not _IS_WORKER_PROCESS and not _IS_PRODUCTION

if _ALLOW_AUTO_CREATE_ALL:
    with app.app_context():
        db.create_all()

from flask_migrate import Migrate
migrate = Migrate(app, db)

# Auto-upgrade: aplica migrations pendentes automaticamente no startup de produção.
# Em dev local, o db.create_all() acima já cria as tabelas.

# _ensure_google_auth_columns removida — colunas já existem e são gerenciadas pelo Flask-Migrate

def _ensure_postgres_legacy_schema_columns():
    if _IS_WORKER_PROCESS or not DATABASE_URL.startswith('postgresql+'):
        return

    statements = [
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS billing_provider VARCHAR(40)",
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS billing_product_id VARCHAR(120)",
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS billing_purchase_token VARCHAR(255)",
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS billing_order_id VARCHAR(120)",
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS billing_auto_renewing BOOLEAN DEFAULT FALSE",
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS last_payment_date DATE",
        "ALTER TABLE IF EXISTS subscriptions ADD COLUMN IF NOT EXISTS created_at TIMESTAMP",
    ]
    try:
        for statement in statements:
            db.session.execute(text(statement))
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        app.logger.exception('[startup] falha ao compatibilizar schema legado: %s', exc)


if not _IS_WORKER_PROCESS:
    with app.app_context():
        _ensure_postgres_legacy_schema_columns()

celery_app = celery_init_app(app)

celery_app.conf.beat_schedule = {
    'expire-subscriptions-hourly': {
        'task': 'app.expire_subscriptions_task',
        'schedule': 3600.0,
    },
}

ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', '').strip().lower()
ADMIN_PANEL_LOGIN = (os.environ.get('ADMIN_PANEL_LOGIN') or ADMIN_EMAIL).strip().lower()
ADMIN_PANEL_ACCESS_KEY = os.environ.get('ADMIN_PANEL_ACCESS_KEY', '').strip()
ADMIN_PANEL_PASSWORD = os.environ.get('ADMIN_PANEL_PASSWORD', '').strip()
ADMIN_PANEL_NAME = (os.environ.get('ADMIN_PANEL_NAME') or 'Painel Admin').strip()
_DEFAULT_PANEL_ADMIN_LOGIN = 'panel-admin@mototracker.local'
TRIAL_DAYS  = int(os.environ.get('TRIAL_DAYS', '7'))
TRIAL_BACKFILL_WINDOW_HOURS = int(os.environ.get('TRIAL_BACKFILL_WINDOW_HOURS', '24'))

# ── JWT helpers (centralizados em auth.py) ───────────────────────────────────
from auth import current_token_payload, current_user, jwt_required, make_token, revoke_user_tokens  # noqa: E402
from datetime import datetime, timedelta, timezone


def _configured_trial_days():
    try:
        from models import AppConfig

        row = db.session.get(AppConfig, 'trial_days')
        days = int(row.value if row and row.value else TRIAL_DAYS)
    except Exception:
        days = TRIAL_DAYS
    return max(1, min(days, 30))


# ── Rate limiting via Redis (sliding window) ─────────────────────────────────
# Muito mais eficiente que a tabela SQL anterior: sem escrita de disco por
# request e sem crescimento indefinido da tabela rate_limits.
_RATE_LIMIT_KEY_VERSION = os.environ.get('RATE_LIMIT_KEY_VERSION', 'v2').strip() or 'v2'

_RATE_LIMITS = {
    'login_ip':         (100, 300),  # limite amplo por IP para evitar abuso sem punir NAT/rede movel
    'login_subject':    (10,  300),  # limite forte por email/conta
    'register_ip':      (30,  3600), # limite amplo por IP para bursts de cadastro
    'register_subject': (5,   3600), # limite por email
    'forgot_ip':        (30,  3600), # limite amplo por IP para bursts de reset
    'forgot_subject':   (5,   3600), # limite por email
    'app_events':       (120, 60),   # 120 eventos por minuto por IP
    'presence':         (240, 60),   # 240 heartbeats por minuto por IP
}

_LOCAL_RATE_LIMITS = {}
_LOCAL_RATE_LIMIT_LOCK = Lock()
_LOCAL_RATE_LIMIT_MAX_KEYS = int(os.environ.get('LOCAL_RATE_LIMIT_MAX_KEYS', '10000'))
_RATE_LIMIT_REDIS_RETRY_SECONDS = int(os.environ.get('RATE_LIMIT_REDIS_RETRY_SECONDS', '30'))
_rate_limit_redis_retry_at = 0.0

def _get_real_ip() -> str:
    """
    Retorna o IP real do cliente.
    Em produção atrás de proxy, o IP confiável costuma vir como o ÚLTIMO
    item do X-Forwarded-For (injetado pela plataforma). Aceitar o PRIMEIRO seria
    trivialmente bypassável via spoofing.
    """
    fwd = request.headers.get('X-Forwarded-For', '').strip()
    if fwd:
        return fwd.split(',')[-1].strip()
    return request.remote_addr or 'unknown'


_redis_client = None

def _get_redis():
    """Retorna um cliente Redis singleton — reutiliza a mesma conexão entre requests."""
    global _redis_client
    if _redis_client is None:
        import redis as _redis
        url = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
        _redis_client = _redis.from_url(
            url, decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    return _redis_client


def _should_fail_closed_rate_limit() -> bool:
    return bool(
        not app.config.get('TESTING')
        and (
            os.environ.get('RAILWAY_ENVIRONMENT')
            or os.environ.get('FLASK_ENV') == 'production'
        )
    )


def _rate_limit_key(endpoint: str, subject: str = '') -> str:
    ip = _get_real_ip()
    subject_norm = (subject or '').strip().lower()
    if subject_norm:
        return f"rl:{_RATE_LIMIT_KEY_VERSION}:{ip}:{endpoint}:{subject_norm}"
    return f"rl:{_RATE_LIMIT_KEY_VERSION}:{ip}:{endpoint}"


def _check_local_rate_limit(key: str, max_calls: int, window: int) -> bool:
    """
    Fallback por processo quando Redis fica indisponivel.
    Nao e tao forte quanto Redis em multiplas instancias, mas evita outage total
    de login enquanto ainda limita abuso basico no worker atual.
    """
    now = datetime.now(timezone.utc).timestamp()
    with _LOCAL_RATE_LIMIT_LOCK:
        if len(_LOCAL_RATE_LIMITS) >= _LOCAL_RATE_LIMIT_MAX_KEYS:
            expired_keys = [
                local_key
                for local_key, (_, expires_at) in _LOCAL_RATE_LIMITS.items()
                if expires_at <= now
            ]
            for local_key in expired_keys:
                _LOCAL_RATE_LIMITS.pop(local_key, None)
            while len(_LOCAL_RATE_LIMITS) >= _LOCAL_RATE_LIMIT_MAX_KEYS:
                _LOCAL_RATE_LIMITS.pop(next(iter(_LOCAL_RATE_LIMITS)), None)

        count, expires_at = _LOCAL_RATE_LIMITS.get(key, (0, now + window))
        if expires_at <= now:
            count = 0
            expires_at = now + window
        count += 1
        _LOCAL_RATE_LIMITS[key] = (count, expires_at)
        return count <= max_calls


def _clear_rate_limit(endpoint: str, subject: str = '') -> None:
    key = _rate_limit_key(endpoint, subject)
    with _LOCAL_RATE_LIMIT_LOCK:
        _LOCAL_RATE_LIMITS.pop(key, None)
    if _rate_limit_redis_is_suppressed():
        return
    try:
        _get_redis().delete(key)
    except Exception as exc:
        _suppress_rate_limit_redis()
        app.logger.info(
            '[rate-limit] nao foi possivel limpar contador redis endpoint=%s subject=%s erro=%s',
            endpoint,
            (subject or '').strip().lower() or '-',
            exc,
        )


def _rate_limit_redis_is_suppressed() -> bool:
    return datetime.now(timezone.utc).timestamp() < _rate_limit_redis_retry_at


def _suppress_rate_limit_redis() -> None:
    global _rate_limit_redis_retry_at
    _rate_limit_redis_retry_at = (
        datetime.now(timezone.utc).timestamp() + _RATE_LIMIT_REDIS_RETRY_SECONDS
    )


def _check_rate_limit(endpoint: str, subject: str = '', *, fail_closed: bool = False) -> bool:
    """
    Sliding window rate limiter usando Redis INCR + EXPIRE.
    Retorna True se a request esta dentro do limite, False se excedeu.
    Em caso de erro no Redis, usa fallback local por processo para evitar
    indisponibilidade total de autenticacao em modo degradado.
    """
    max_calls, window = _RATE_LIMITS.get(endpoint, (20, 60))
    subject_norm = (subject or '').strip().lower()
    key = _rate_limit_key(endpoint, subject)
    if _rate_limit_redis_is_suppressed():
        return _check_local_rate_limit(key, max_calls, window)
    try:
        r = _get_redis()
        count = r.incr(key)
        if count == 1:
            r.expire(key, window)  # define TTL apenas na primeira chamada
        return count <= max_calls
    except Exception as exc:
        effective_fail_closed = bool(fail_closed and _should_fail_closed_rate_limit())
        app.logger.warning(
            '[rate-limit] redis indisponivel endpoint=%s subject=%s fail_closed=%s erro=%s',
            endpoint,
            subject_norm or '-',
            effective_fail_closed,
            exc,
        )
        _suppress_rate_limit_redis()
        return _check_local_rate_limit(key, max_calls, window)

# jwt_required, current_user e make_token já são importados de auth.py


def dispatch_task(task, *args, **kwargs):
    """
    Dispara task via Celery quando disponÃ­vel.
    Em modo web-only (INLINE_BACKGROUND_JOBS=true), executa inline para nÃ£o
    depender de worker dedicado.
    """
    if _INLINE_BACKGROUND_JOBS and not _IS_WORKER_PROCESS:
        return task(*args, **kwargs)
    try:
        return task.delay(*args, **kwargs)
    except Exception as exc:
        app.logger.warning(f'[tasks] fallback sÃ­ncrono para {getattr(task, "name", task)}: {exc}')
        return task(*args, **kwargs)


def _run_inline_expiry_sweep_if_due():
    """
    Substitui o Celery Beat em ambientes com apenas o processo web.
    A execuÃ§Ã£o Ã© acionada pelo healthcheck e limitada por timestamp em AppConfig.
    """
    if not _INLINE_EXPIRY_SWEEP or _IS_WORKER_PROCESS:
        return
    if not _inline_expiry_lock.acquire(blocking=False):
        return
    try:
        from models import AppConfig

        now = datetime.now(timezone.utc)
        key = 'inline_expire_subscriptions_last_run'
        row = db.session.get(AppConfig, key)
        last_run = None
        if row and row.value:
            try:
                last_run = datetime.fromisoformat(row.value)
            except ValueError:
                last_run = None
        if last_run and last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=timezone.utc)
        if last_run and (now - last_run).total_seconds() < _EXPIRY_SWEEP_INTERVAL_SECONDS:
            return

        if row:
            row.value = now.isoformat()
            row.updated_at = now
        else:
            row = AppConfig(key=key, value=now.isoformat())
            db.session.add(row)
        db.session.commit()

        expire_subscriptions_task()
    except Exception as exc:
        db.session.rollback()
        app.logger.exception(f'[inline-expiry] falha ao executar sweep inline: {exc}')
    finally:
        _inline_expiry_lock.release()


def _panel_admin_login_candidates() -> set[str]:
    fallback_login = _DEFAULT_PANEL_ADMIN_LOGIN if _panel_admin_access_key() else ''
    return {
        candidate
        for candidate in (ADMIN_PANEL_LOGIN, ADMIN_EMAIL, fallback_login)
        if str(candidate or '').strip()
    }


def _primary_panel_admin_login() -> str:
    for candidate in (ADMIN_PANEL_LOGIN, ADMIN_EMAIL):
        normalized = str(candidate or '').strip().lower()
        if normalized:
            return normalized
    if _panel_admin_access_key():
        return _DEFAULT_PANEL_ADMIN_LOGIN
    return ''


def _is_panel_admin_login(login_value: str) -> bool:
    normalized = str(login_value or '').strip().lower()
    return bool(normalized and normalized in _panel_admin_login_candidates())


def _panel_admin_access_key() -> str:
    return str(ADMIN_PANEL_ACCESS_KEY or ADMIN_PANEL_PASSWORD or '').strip()


def _panel_admin_password() -> str:
    return _panel_admin_access_key()


def _panel_access_key_from_payload(payload: dict) -> str:
    if 'access_key' in payload:
        return str(payload.get('access_key') or '')
    if not str(payload.get('email') or '').strip() and 'password' in payload:
        return str(payload.get('password') or '')
    return ''


def _safe_check_password(user, password: str, context: str = 'auth') -> bool:
    try:
        return bool(user and user.password_hash and user.check_password(password))
    except Exception as exc:
        app.logger.warning(
            '[auth] falha ao verificar senha context=%s user_id=%s erro=%s',
            context,
            getattr(user, 'id', None),
            exc,
        )
        return False


def _find_existing_panel_admin_by_password(access_key: str):
    if _IS_WORKER_PROCESS or _panel_admin_access_key():
        return None
    candidate_by_id = {}
    configured_logins = [
        str(candidate or '').strip().lower()
        for candidate in (ADMIN_PANEL_LOGIN, ADMIN_EMAIL)
        if str(candidate or '').strip()
    ]
    if configured_logins:
        configured_users = (
            User.query
            .filter(User.email.in_(configured_logins))
            .order_by(User.id.asc())
            .all()
        )
        candidate_by_id.update({candidate.id: candidate for candidate in configured_users})
    admin_users = User.query.filter_by(is_admin=True).order_by(User.id.asc()).all()
    candidate_by_id.update({candidate.id: candidate for candidate in admin_users})

    candidates = list(candidate_by_id.values())
    for candidate in candidates:
        if _safe_check_password(candidate, access_key, 'panel-existing-admin-password'):
            if not candidate.is_admin:
                candidate.is_admin = True
                db.session.commit()
            return candidate
    return None


def _existing_panel_admin_response(user):
    return {
        'token': make_token(user.id, is_admin=True),
        'user': {
            'id': user.id,
            'public_id': getattr(user, 'public_id', f'MT-{int(user.id):05d}'),
            'email': str(getattr(user, 'email', '') or ''),
            'name': str(getattr(user, 'name', '') or ADMIN_PANEL_NAME or 'Painel Admin'),
            'is_admin': True,
            'auth_provider': str(getattr(user, 'auth_provider', '') or 'email'),
            'google_linked': bool(getattr(user, 'google_linked', False)),
            'google_email': getattr(user, 'google_email', None),
        },
        'subscription': {
            'plan': 'pro',
            'status': 'lifetime',
            'expires_at': None,
            'mp_subscription_id': None,
            'billing_provider': None,
            'billing_product_id': None,
            'billing_auto_renewing': False,
        },
        'is_new_user': False,
        'should_show_trial_modal': False,
    }


def _ensure_panel_admin(login_value: str = ''):
    """
    Garante que o admin do painel exista no banco do ambiente novo.
    Aceita login em formato nÃ£o-RFC, como `mateus@painel`, sem afrouxar a
    validaÃ§Ã£o dos usuÃ¡rios normais.
    """
    admin_login = str(login_value or _primary_panel_admin_login()).strip().lower()
    if admin_login not in _panel_admin_login_candidates():
        admin_login = _primary_panel_admin_login()

    admin_access_key = _panel_admin_access_key()
    if _IS_WORKER_PROCESS or not admin_login or not admin_access_key:
        return

    from models import Subscription

    user = User.query.filter_by(email=admin_login).first()
    if not user:
        user = User(
            email=admin_login,
            name=ADMIN_PANEL_NAME or 'Painel Admin',
            is_admin=True,
            auth_provider='email',
        )
        db.session.add(user)
        db.session.flush()

    changed = False
    if not user.is_admin:
        user.is_admin = True
        changed = True
    if not user.name:
        user.name = ADMIN_PANEL_NAME or 'Painel Admin'
        changed = True
    if user.auth_provider != 'email':
        user.auth_provider = 'email'
        changed = True
    if not _safe_check_password(user, admin_access_key, 'panel-bootstrap'):
        user.set_password(admin_access_key)
        changed = True

    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='pro', status='lifetime', expiry_date=None)
        db.session.add(sub)
        changed = True
    elif sub.plan != 'pro' or sub.status != 'lifetime' or sub.expiry_date is not None:
        sub.plan = 'pro'
        sub.status = 'lifetime'
        sub.expiry_date = None
        changed = True

    if changed:
        db.session.commit()


def _default_subscription_for_user(user):
    from models import Subscription

    if user.is_admin:
        return Subscription(user_id=user.id, plan='pro', status='lifetime', expiry_date=None)
    return Subscription(user_id=user.id, plan='free', status='free')


def _ensure_response_subscription(user):
    """
    Monta a assinatura para a resposta de login sem depender do relationship
    uselist=False. Em produção, dados legados/duplicados ou schema divergente
    podem fazer `user.subscription` levantar 500 e bloquear login.
    """
    from models import Subscription

    try:
        sub = (
            Subscription.query
            .filter_by(user_id=user.id)
            .order_by(Subscription.id.asc())
            .first()
        )
    except Exception as exc:
        db.session.rollback()
        app.logger.exception('[auth] falha ao buscar assinatura no login user_id=%s: %s', user.id, exc)
        return _default_subscription_for_user(user)

    if not sub:
        sub = _default_subscription_for_user(user)
        db.session.add(sub)
        try:
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            app.logger.exception('[auth] falha ao criar assinatura no login user_id=%s: %s', user.id, exc)
            return _default_subscription_for_user(user)
        return sub

    if user.is_admin and (sub.plan != 'pro' or sub.status != 'lifetime' or sub.expiry_date is not None):
        sub.plan = 'pro'
        sub.status = 'lifetime'
        sub.expiry_date = None
        try:
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            app.logger.exception('[auth] falha ao atualizar assinatura admin user_id=%s: %s', user.id, exc)
            return _default_subscription_for_user(user)

    return sub


def _trial_expiry_from_now():
    return datetime.now(timezone.utc) + timedelta(days=_configured_trial_days())


def _grant_trial_subscription(sub, expiry_date):
    changed = False
    if sub.plan != 'pro':
        sub.plan = 'pro'
        changed = True
    if sub.status != 'trial':
        sub.status = 'trial'
        changed = True
    current_expiry = sub.expiry_date
    if current_expiry and current_expiry.tzinfo is None:
        current_expiry = current_expiry.replace(tzinfo=timezone.utc)
    if not current_expiry or current_expiry < expiry_date:
        sub.expiry_date = expiry_date
        changed = True
    return changed


def _grant_recent_accounts_trial():
    if _IS_WORKER_PROCESS:
        return 0

    from models import Subscription

    cutoff = datetime.now(timezone.utc) - timedelta(hours=TRIAL_BACKFILL_WINDOW_HOURS)
    users = (
        User.query
        .filter(User.is_admin.is_(False))
        .filter(User.created_at >= cutoff)
        .order_by(User.id.asc())
        .all()
    )
    changed_count = 0
    expiry_date = _trial_expiry_from_now()
    trial_days = _configured_trial_days()

    for user in users:
        sub = (
            Subscription.query
            .filter_by(user_id=user.id)
            .order_by(Subscription.id.asc())
            .first()
        )
        if not sub:
            db.session.add(Subscription(
                user_id=user.id,
                plan='pro',
                status='trial',
                expiry_date=expiry_date,
            ))
            changed_count += 1
            continue
        if sub.status in {'active', 'lifetime', 'banned'}:
            continue
        if _grant_trial_subscription(sub, expiry_date):
            changed_count += 1

    if changed_count:
        db.session.commit()
        app.logger.info('[startup] trial de %s dias aplicado a %s contas recentes', trial_days, changed_count)
    return changed_count


if not _IS_WORKER_PROCESS:
    with app.app_context():
        for _admin_login in sorted(_panel_admin_login_candidates()):
            _ensure_panel_admin(_admin_login)
        _grant_recent_accounts_trial()


def user_response(user):
    sub = _ensure_response_subscription(user)
    should_show_trial_modal = bool(
        not user.is_admin
        and sub.status == 'trial'
    )
    return {
        'token': make_token(user.id, is_admin=user.is_admin),
        'user': {
            'id':        user.id,
            'public_id': user.public_id,
            'email':     user.email,
            'name':      user.name,
            'is_admin':  user.is_admin,
            'auth_provider': user.auth_provider or 'email',
            'google_linked': bool(user.google_linked),
            'google_email': user.google_email,
        },
        'subscription': sub.to_dict(),
        'is_new_user': should_show_trial_modal,
        'should_show_trial_modal': should_show_trial_modal,
    }

# ── Auth endpoints ─────────────────────────────────────────────────────────────
def _cancel_recurring_subscription_before_account_deletion(user):
    sub = getattr(user, 'subscription', None)
    recurring_id = str(getattr(sub, 'mp_subscription_id', '') or '').strip()
    if not recurring_id:
        return

    try:
        from routes.subscription import MP_API, _is_recurring_subscription_id, mp_access_token
    except Exception as exc:
        app.logger.warning(f'[ACCOUNT_DELETE] Falha ao carregar integracao de assinatura: {exc}')
        return

    if not _is_recurring_subscription_id(recurring_id):
        return

    token = mp_access_token()
    if not token:
        raise RuntimeError(
            'Nao foi possivel cancelar sua assinatura recorrente automaticamente. '
            'Entre em contato com o suporte antes de excluir a conta.'
        )

    import requests

    response = requests.patch(
        f'{MP_API}/preapproval/{recurring_id}',
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        },
        json={'status': 'cancelled'},
        timeout=15,
    )

    if response.status_code >= 400:
        app.logger.error(
            '[ACCOUNT_DELETE] Mercado Pago cancelamento falhou: status=%s body=%s',
            response.status_code,
            response.text[:300],
        )
        raise RuntimeError(
            'Nao foi possivel cancelar sua assinatura recorrente automaticamente. '
            'Entre em contato com o suporte antes de excluir a conta.'
        )


def _delete_account_related_rows(user_id: int):
    from models import AppConfig, DeviceTrial, Entry, Gasto, Goal, MaintenanceLog, Part, Subscription

    cleanup_steps = [
        (
            'app_config',
            lambda: AppConfig.query.filter_by(key=f'assigned_coupon_user_{user_id}').delete(
                synchronize_session=False
            ),
        ),
        (
            'maintenance_logs',
            lambda: MaintenanceLog.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
        (
            'device_trials',
            lambda: DeviceTrial.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
        (
            'entries',
            lambda: Entry.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
        (
            'parts',
            lambda: Part.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
        (
            'gastos',
            lambda: Gasto.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
        (
            'goals',
            lambda: Goal.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
        (
            'subscriptions',
            lambda: Subscription.query.filter_by(user_id=user_id).delete(
                synchronize_session=False
            ),
        ),
    ]

    for label, cleanup in cleanup_steps:
        try:
            cleanup()
        except Exception as exc:
            db.session.rollback()
            app.logger.warning(
                '[ACCOUNT_DELETE] Limpeza auxiliar ignorada user_id=%s tabela=%s erro=%s',
                user_id,
                label,
                exc,
            )


def _reject_impersonated_session(action_label: str):
    payload = current_token_payload()
    if payload.get('impersonated_by'):
        return jsonify({'error': f'Sessoes de impersonacao nao podem {action_label}.'}), 403
    return None


from schemas import LoginSchema, RegisterSchema, ForgotPasswordSchema, ResetPasswordSchema, GoogleTokenSchema, validate_string


def _health_payload():
    return {
        'ok': True,
        'status': 'ok',
        'ts': datetime.now(timezone.utc).isoformat(),
    }


def _readiness_status():
    checks = {
        'db': 'ok',
        'redis': 'ok',
    }
    http_status = 200
    status = 'ok'

    try:
        db.session.execute(text('SELECT 1'))
    except Exception as exc:
        checks['db'] = 'error'
        checks['redis'] = 'unknown'
        status = 'error'
        http_status = 503
        app.logger.warning('[readiness] banco indisponivel: %s', exc)

    if http_status == 200:
        try:
            _get_redis().ping()
        except Exception as exc:
            checks['redis'] = 'degraded'
            status = 'degraded'
            app.logger.warning('[readiness] redis indisponivel: %s', exc)

    return {
        'ok': http_status == 200,
        'status': status,
        'checks': checks,
        'ts': datetime.now(timezone.utc).isoformat(),
    }, http_status


@app.route('/api/health')
def health():
    return jsonify(_health_payload())


app.add_url_rule('/health', endpoint='health_alias', view_func=health)


@app.route('/api/readiness')
def readiness():
    payload, status_code = _readiness_status()
    return jsonify(payload), status_code


app.add_url_rule('/readiness', endpoint='readiness_alias', view_func=readiness)


@app.route('/api/ops/inline-expiry-sweep')
def ops_inline_expiry_sweep():
    _run_inline_expiry_sweep_if_due()
    return jsonify({
        'ok': True,
        'enabled': bool(_INLINE_EXPIRY_SWEEP and not _IS_WORKER_PROCESS),
        'ts': datetime.now(timezone.utc).isoformat(),
    })

@app.route('/api/auth/login', methods=['POST'])
def login():
    payload = request.get_json() or {}
    panel_access_key = _panel_access_key_from_payload(payload)
    if panel_access_key:
        try:
            access_key = validate_string(panel_access_key, 'Chave de acesso')
        except ValueError as e:
            return jsonify({'error': str(e)}), 400

        configured_access_key = _panel_admin_access_key()
        if not configured_access_key:
            existing_admin = _find_existing_panel_admin_by_password(access_key)
            if existing_admin:
                _clear_rate_limit('login_subject', 'panel-admin-key')
                return jsonify(_existing_panel_admin_response(existing_admin))
            if not _check_rate_limit('login_subject', 'panel-admin-key', fail_closed=True):
                return jsonify({'error': 'Muitas tentativas. Aguarde alguns minutos e tente novamente.'}), 429
            app.logger.error('[auth.login] painel admin sem ADMIN_PANEL_ACCESS_KEY e sem admin existente compativel')
            return jsonify({'error': 'Painel administrativo nao configurado.'}), 503

        email = _primary_panel_admin_login()
        if not email:
            app.logger.error('[auth.login] painel admin sem ADMIN_PANEL_LOGIN/ADMIN_PANEL_ACCESS_KEY configurado')
            return jsonify({'error': 'Painel administrativo nao configurado.'}), 503

        _ensure_panel_admin(email)
        user = User.query.filter_by(email=email).first()
        if not _safe_check_password(user, access_key, 'panel-access-key-login'):
            if not _check_rate_limit('login_subject', 'panel-admin-key', fail_closed=True):
                return jsonify({'error': 'Muitas tentativas. Aguarde alguns minutos e tente novamente.'}), 429
            return jsonify({'error': 'Chave de acesso invalida'}), 401
        _clear_rate_limit('login_subject', 'panel-admin-key')
        return jsonify(user_response(user))

    try:
        data = LoginSchema(**payload)
        email = data.email
        password = data.password
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    user = User.query.filter_by(email=email).first()
    if user and user.is_admin:
        return jsonify({'error': 'Email ou senha incorretos'}), 401
    if not _safe_check_password(user, password, 'login'):
        if not _check_rate_limit('login_subject', email, fail_closed=True):
            return jsonify({'error': 'Muitas tentativas para este usuário. Aguarde alguns minutos e tente novamente.'}), 429
        return jsonify({'error': 'Email ou senha incorretos'}), 401
    _clear_rate_limit('login_subject', email)
    return jsonify(user_response(user))


def _registration_error(stage: str, exc: Exception):
    db.session.rollback()
    app.logger.exception('[auth.register] falha stage=%s', stage)
    return jsonify({
        'error': 'Erro no servidor. Tente novamente em instantes.',
        'code': f'register_{stage}',
    }), 500


def _create_registration_subscription(user_id: int, is_admin: bool, raw_device_id: str):
    from models import Subscription, DeviceTrial

    if Subscription.query.filter_by(user_id=user_id).first():
        return

    if is_admin:
        db.session.add(Subscription(
            user_id=user_id,
            plan='pro',
            status='lifetime',
            expiry_date=None,
        ))
        db.session.commit()
        return

    device_id = (raw_device_id or '').strip()
    sub = Subscription(
        user_id=user_id,
        plan='pro',
        status='trial',
        expiry_date=_trial_expiry_from_now(),
    )
    if device_id and not DeviceTrial.query.filter_by(device_id=device_id).first():
        db.session.add(DeviceTrial(device_id=device_id, user_id=user_id))

    db.session.add(sub)
    db.session.commit()


def _ensure_free_registration_subscription(user_id: int):
    from models import Subscription

    if Subscription.query.filter_by(user_id=user_id).first():
        return
    db.session.add(Subscription(user_id=user_id, plan='free', status='free'))
    db.session.commit()


@app.route('/api/auth/register', methods=['POST'])
def register():
    if not _check_rate_limit('register_ip', fail_closed=True):
        return jsonify({'error': 'Muitas tentativas. Aguarde antes de criar uma nova conta.'}), 429
    try:
        data = RegisterSchema(**(request.get_json() or {}))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    if not _check_rate_limit('register_subject', data.email, fail_closed=True):
        return jsonify({'error': 'Muitas tentativas para este email. Aguarde antes de tentar novamente.'}), 429

    try:
        if User.query.filter_by(email=data.email).first():
            return jsonify({'error': 'Nao foi possivel criar a conta. Verifique os dados e tente novamente.'}), 409

        is_admin = bool(ADMIN_EMAIL and data.email == ADMIN_EMAIL)
        user = User(email=data.email, name=data.name, is_admin=is_admin, auth_provider='email')
        user.set_password(data.password)
        db.session.add(user)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        try:
            if User.query.filter_by(email=data.email).first():
                return jsonify({'error': 'Nao foi possivel criar a conta. Verifique os dados e tente novamente.'}), 409
        except Exception:
            db.session.rollback()
        return _registration_error('user_integrity', exc)
    except Exception as exc:
        return _registration_error('user_commit', exc)

    user_id = user.id
    try:
        _create_registration_subscription(user_id, is_admin, data.device_id)
    except IntegrityError as exc:
        db.session.rollback()
        app.logger.warning('[auth.register] conflito ao criar assinatura/trial user_id=%s: %s', user_id, exc)
        try:
            _ensure_free_registration_subscription(user_id)
        except Exception as fallback_exc:
            db.session.rollback()
            app.logger.exception('[auth.register] fallback free falhou user_id=%s: %s', user_id, fallback_exc)
    except Exception as exc:
        db.session.rollback()
        app.logger.exception('[auth.register] assinatura/trial indisponivel user_id=%s: %s', user_id, exc)

    user = db.session.get(User, user_id) or user
    return jsonify(user_response(user)), 201

def _verify_google_id_token(id_token: str):
    import urllib.request
    import urllib.parse
    import json as _json
    encoded = urllib.parse.quote_plus(id_token)
    req = urllib.request.Request(
        f'https://oauth2.googleapis.com/tokeninfo?id_token={encoded}',
        method='GET',
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = _json.loads(resp.read().decode())
    except Exception:
        return None, 'Não foi possível validar o token Google.'
    if payload.get('error_description') or payload.get('error'):
        return None, 'Token Google inválido.'
    sub = str(payload.get('sub') or '').strip()
    email = str(payload.get('email') or '').strip().lower()
    name = str(payload.get('name') or '').strip()
    aud = str(payload.get('aud') or '').strip()
    if not sub or not email:
        return None, 'Token Google sem dados obrigatórios.'
    
    expected_android_aud_prod = os.environ.get('GOOGLE_ANDROID_CLIENT_ID_PROD', '').strip()
    expected_android_aud_preview = os.environ.get('GOOGLE_ANDROID_CLIENT_ID_PREVIEW', '').strip()
    expected_web_aud = os.environ.get('GOOGLE_WEB_CLIENT_ID', '').strip()
    
    valid_auds = [a for a in [expected_android_aud_prod, expected_android_aud_preview, expected_web_aud] if a]
    
    if valid_auds and aud not in valid_auds:
        return None, 'Token Google não pertence ao aplicativo configurado.'
        
    return {'sub': sub, 'email': email, 'name': name}, None

@app.route('/auth/google/login', methods=['POST'])
@app.route('/api/auth/google/login', methods=['POST'])
def google_login():
    try:
        data = GoogleTokenSchema(**(request.get_json() or {}))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    info, err = _verify_google_id_token(data.id_token)
    if err:
        if not _check_rate_limit('login_ip', fail_closed=True):
            return jsonify({'error': 'Muitas tentativas. Aguarde alguns minutos e tente novamente.'}), 429
        return jsonify({'error': err}), 401

    user = User.query.filter_by(google_sub=info['sub']).first()
    if user:
        if not user.google_linked:
            user.google_linked = True
            db.session.commit()
        return jsonify(user_response(user))

    existing_by_email = User.query.filter_by(email=info['email']).first()
    if existing_by_email:
        if existing_by_email.google_linked and existing_by_email.google_sub == info['sub']:
            return jsonify(user_response(existing_by_email))
        return jsonify({'error': 'Esta conta já existe com e-mail/senha. Faça login normalmente e vincule o Google no Perfil.'}), 409

    is_admin = bool(ADMIN_EMAIL and info['email'] == ADMIN_EMAIL)
    user = User(
        email=info['email'],
        name=info['name'] or info['email'].split('@', 1)[0],
        is_admin=is_admin,
        auth_provider='google',
        google_sub=info['sub'],
        google_email=info['email'],
        google_linked=True,
    )
    db.session.add(user)
    db.session.flush()
    from models import Subscription, DeviceTrial
    from datetime import datetime, timezone, timedelta
    if is_admin:
        sub = Subscription(user_id=user.id, plan='pro', status='lifetime', expiry_date=None)
    else:
        device_id = (data.device_id or '').strip()
        device_already_used = bool(
            device_id and DeviceTrial.query.filter_by(device_id=device_id).first()
        )
        if not device_id or device_already_used:
            sub = Subscription(user_id=user.id, plan='free', status='free')
        else:
            trial_end = datetime.now(timezone.utc) + timedelta(days=_configured_trial_days())
            sub = Subscription(
                user_id=user.id,
                plan='pro',
                status='trial',
                expiry_date=trial_end,
            )
            db.session.add(DeviceTrial(device_id=device_id, user_id=user.id))
    db.session.add(sub)
    db.session.commit()
    return jsonify(user_response(user)), 201

@app.route('/auth/google/link', methods=['POST'])
@app.route('/api/auth/google/link', methods=['POST'])
@jwt_required
def google_link():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    if user.auth_provider == 'google':
        return jsonify({'error': 'Esta conta já usa login Google.'}), 400
    try:
        data = GoogleTokenSchema(**(request.get_json() or {}))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    info, err = _verify_google_id_token(data.id_token)
    if err:
        return jsonify({'error': err}), 401
    another = User.query.filter_by(google_sub=info['sub']).first()
    if another and another.id != user.id:
        return jsonify({'error': 'Esta conta Google já está vinculada a outro usuário.'}), 409
    user.google_sub = info['sub']
    user.google_email = info['email']
    user.google_linked = True
    db.session.commit()
    return jsonify({'ok': True, 'user': user.to_dict()})

@app.route('/api/app/events', methods=['POST'])
@jwt_required
def app_events():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    if not _check_rate_limit('app_events', str(user.id)):
        return jsonify({'error': 'Muitas requisições de evento. Aguarde e tente novamente.'}), 429
    body = request.get_json() or {}
    event = str(body.get('event', '')).strip()
    payload = body.get('payload') if isinstance(body.get('payload'), dict) else {}
    if not event:
        return jsonify({'error': 'Evento inválido'}), 400
    app.logger.info(f'[APP_EVENT] user_id={user.id} event={event} payload={payload}')
    return jsonify({'ok': True})


@app.route('/api/app/presence', methods=['POST'])
@jwt_required
def app_presence():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    if not _check_rate_limit('presence', str(user.id)):
        return jsonify({'error': 'Muitas atualizações de presença. Aguarde alguns segundos.'}), 429
    from models import AppConfig
    import time
    key = f'presence_user_{user.id}'
    now_ts = str(int(time.time()))
    row = db.session.get(AppConfig, key)
    if row:
        row.value = now_ts
    else:
        row = AppConfig(key=key, value=now_ts)
        db.session.add(row)
    db.session.commit()
    return jsonify({'ok': True})


@celery_app.task(name="app.send_email_task")
def send_email_task(to_email, subject, html_body):
    provider = os.environ.get('EMAIL_PROVIDER', 'resend').strip().lower()
    if provider == 'brave':
        provider = 'brevo'
    from_addr = os.environ.get('EMAIL_FROM', 'Moto Tracker <onboarding@resend.dev>')
    try:
        import urllib.request
        import urllib.error
        import json as _json
        import re

        if provider == 'brevo':
            api_key = (os.environ.get('BREVO_API_KEY', '') or os.environ.get('BRAVE_API_KEY', '')).strip()
            if not api_key:
                app.logger.warning(f'[EMAIL] BREVO_API_KEY/BRAVE_API_KEY ausente. Para: {to_email} | {subject}')
                return False
            from_email = os.environ.get('EMAIL_FROM_ADDRESS', '').strip()
            from_name = os.environ.get('EMAIL_FROM_NAME', '').strip()
            if not from_email:
                m = re.search(r'<([^>]+)>', from_addr)
                if m:
                    from_email = m.group(1).strip()
                    if not from_name:
                        from_name = from_addr.split('<', 1)[0].strip()
                else:
                    from_email = from_addr.strip()
            if not from_name:
                from_name = 'Moto Tracker'

            payload = _json.dumps({
                'sender': {'name': from_name, 'email': from_email},
                'to': [{'email': to_email}],
                'subject': subject,
                'htmlContent': html_body,
            }).encode()
            req = urllib.request.Request(
                'https://api.brevo.com/v3/smtp/email',
                data=payload,
                headers={
                    'api-key': api_key,
                    'Content-Type': 'application/json',
                    'Accept': 'application/json',
                },
                method='POST',
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                app.logger.info(f'[EMAIL] Enviado via Brevo para {to_email}: {resp.status}')
                return True

        api_key = os.environ.get('RESEND_API_KEY', '')
        if not api_key:
            app.logger.warning(f'[EMAIL] RESEND_API_KEY ausente. Para: {to_email} | {subject}')
            return False
        payload = _json.dumps({
            'from': from_addr,
            'to': [to_email],
            'subject': subject,
            'html': html_body,
        }).encode()
        req = urllib.request.Request(
            'https://api.resend.com/emails',
            data=payload,
            headers={
                'Authorization': f'Bearer {api_key}',
                'Content-Type': 'application/json',
            },
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            app.logger.info(f'[EMAIL] Enviado via Resend para {to_email}: {resp.status}')
            return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode(errors='ignore')
        app.logger.error(f'[EMAIL] Erro HTTP {e.code} ({provider}) para {to_email}: {err_msg}')
        return False
    except Exception as e:
        app.logger.error(f'[EMAIL] Erro inesperado ({provider}) para {to_email}: {e}')
        return False

def send_email(to_email, subject, html_body):
    return dispatch_task(send_email_task, to_email, subject, html_body)


@app.route('/api/auth/forgot-password', methods=['POST'])
def forgot_password():
    if not _check_rate_limit('forgot_ip', fail_closed=True):
        return jsonify({'error': 'Muitas tentativas. Aguarde antes de solicitar outro link.'}), 429
    try:
        data = ForgotPasswordSchema(**(request.get_json() or {}))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if not _check_rate_limit('forgot_subject', data.email, fail_closed=True):
        return jsonify({'error': 'Muitas tentativas para este email. Aguarde antes de solicitar outro link.'}), 429

    user = User.query.filter_by(email=data.email).first()
    if user:
        import secrets
        import hashlib
        token   = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(hours=2)
        user.reset_token         = hashlib.sha256(token.encode()).hexdigest()
        user.reset_token_expires = expires
        db.session.commit()
        reset_link = f"mototracker://reset-password?token={token}"
        app_url    = os.environ.get('APP_URL', 'http://localhost:5000')
        fallback_link = f"{app_url}/reset-password?token={token}"
        button_style = (
            "display:inline-block;background:#FFD100;color:#000;font-weight:900;"
            "padding:14px 28px;border-radius:8px;text-decoration:none;margin:16px 0"
        )
        html = f"""
        <div style="font-family:sans-serif;max-width:480px;margin:auto;background:#111;color:#fff;padding:32px;border-radius:12px">
          <h1 style="color:#FFD100;margin-bottom:8px">🛵 Moto Tracker</h1>
          <p style="color:#999">Você solicitou a redefinição de senha.</p>
          <a href="{reset_link}" style="{button_style}">
            REDEFINIR SENHA NO APP
          </a>
          <p style="color:#666;font-size:12px">
            Se o botão acima não abrir o app, <a href="{fallback_link}" style="color:#FFD100">clique aqui</a>.
          </p>
          <p style="color:#666;font-size:12px">Link válido por 2 horas. Se não foi você, ignore este email.</p>
        </div>
        """
        send_email(data.email, "Redefinição de senha — Moto Tracker", html)
        app.logger.info(f"[RESET] link gerado para {data.email}")
    return jsonify({'ok': True, 'message': 'Se o email existir, você receberá o link em breve.'})


@app.route('/api/auth/reset-password', methods=['POST'])
def reset_password():
    import hashlib
    try:
        data = ResetPasswordSchema(**(request.get_json() or {}))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    token_hash = hashlib.sha256(data.token.encode()).hexdigest()
    user = User.query.filter_by(reset_token=token_hash).first()
    if not user or not user.reset_token_expires:
        return jsonify({'error': 'Token inválido ou expirado'}), 400
    from datetime import datetime, timezone
    if datetime.now(timezone.utc) > user.reset_token_expires.replace(tzinfo=timezone.utc):
        return jsonify({'error': 'Token expirado'}), 400
    user.set_password(data.password)
    user.reset_token         = None
    user.reset_token_expires = None
    db.session.commit()
    return jsonify({'ok': True, 'message': 'Senha redefinida com sucesso!'})

# ── /api/me ────────────────────────────────────────────────────────────────────
@app.route('/api/me', methods=['GET', 'DELETE'])
@jwt_required
def api_me():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    if request.method == 'DELETE':
        impersonation_error = _reject_impersonated_session('excluir contas')
        if impersonation_error:
            return impersonation_error
        payload = request.get_json(silent=True) or {}
        confirmation = str(payload.get('confirmation') or '').strip().upper()
        if confirmation != 'EXCLUIR':
            return jsonify({'error': 'Digite EXCLUIR para confirmar a exclusao da conta.'}), 400
        if user.is_admin:
            return jsonify({'error': 'Contas administrativas nao podem ser excluidas por este fluxo.'}), 403
        if (user.auth_provider or 'email') == 'email':
            password = str(payload.get('password') or '')
            if not password:
                return jsonify({'error': 'Informe sua senha atual para excluir a conta.'}), 400
            if not _safe_check_password(user, password, 'account-delete'):
                return jsonify({'error': 'Senha atual incorreta.'}), 400

        user_id = user.id
        try:
            try:
                _cancel_recurring_subscription_before_account_deletion(user)
            except RuntimeError:
                raise
            except Exception as exc:
                db.session.rollback()
                app.logger.warning(
                    '[ACCOUNT_DELETE] Verificacao de assinatura recorrente ignorada user_id=%s erro=%s',
                    user_id,
                    exc,
                )
            _delete_account_related_rows(user_id)
            User.query.filter_by(id=user_id).delete(synchronize_session=False)
            db.session.commit()
            app.logger.info('[ACCOUNT_DELETE] Conta excluida com sucesso: user_id=%s', user_id)
            return jsonify({'ok': True, 'message': 'Conta excluida com sucesso.'})
        except RuntimeError as exc:
            db.session.rollback()
            return jsonify({'error': str(exc)}), 409
        except Exception:
            db.session.rollback()
            app.logger.exception('[ACCOUNT_DELETE] Falha inesperada ao excluir conta: user_id=%s', user_id)
            return jsonify({'error': 'Nao foi possivel excluir sua conta agora.'}), 500

    from models import Subscription
    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    data = user.to_dict()
    data['subscription'] = sub.to_dict()
    return jsonify(data)

@app.route('/api/summary')
@jwt_required
def api_summary():
    from models import Entry
    from sqlalchemy import func
    from datetime import date
    user  = current_user()
    today = date.today()
    mes_inicio = today.replace(day=1)

    # Uma única query SQL com agregação — sem trazer objetos para o Python
    result = db.session.query(
        func.coalesce(func.sum(Entry.valor), 0.0).label('total_mes'),
        func.coalesce(func.sum(Entry.trip),  0.0).label('total_km'),
        func.count(func.distinct(Entry.date)).label('dias_rodado'),
    ).filter(
        Entry.user_id == user.id,
        Entry.date >= mes_inicio,
    ).one()

    total_mes   = float(result.total_mes)
    total_km    = float(result.total_km)
    dias_rodado = int(result.dias_rodado)

    return jsonify({
        'total_mes':   total_mes,
        'total_km':    total_km,
        'dias_rodado': dias_rodado,
        'media_dia':   round(total_mes / dias_rodado, 2) if dias_rodado else 0,
    })

# ── /api/me/name ───────────────────────────────────────────────────────────────
@app.route('/api/me/name', methods=['PUT'])
@jwt_required
def update_name():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    data = request.get_json() or {}
    name = data.get('name', '').strip()
    if not name:
        return jsonify({'error': 'Nome não pode ser vazio'}), 400
    user.name = name
    db.session.commit()
    return jsonify(user.to_dict())


# ── /api/me/password ───────────────────────────────────────────────────────────
@app.route('/api/me/password', methods=['PUT'])
@jwt_required
def update_password():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    impersonation_error = _reject_impersonated_session('alterar senhas')
    if impersonation_error:
        return impersonation_error
    data = request.get_json() or {}
    old_password = data.get('old_password', '')
    new_password = data.get('new_password', '')
    if not _safe_check_password(user, old_password, 'password-change'):
        return jsonify({'error': 'Senha atual incorreta'}), 400
    if len(new_password) < 8:
        return jsonify({'error': 'Nova senha deve ter ao menos 8 caracteres'}), 400
    user.set_password(new_password)
    next_token_version = revoke_user_tokens(user.id)
    db.session.commit()
    return jsonify({
        'ok': True,
        'token': make_token(user.id, is_admin=user.is_admin, token_version=next_token_version),
    })

# ── /api/me/push-token ─────────────────────────────────────────────────────────
@app.route('/api/me/push-token', methods=['POST'])
@jwt_required
def update_push_token():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    if not _check_rate_limit('presence', str(user.id)):
        return jsonify({'error': 'Muitas atualizações. Aguarde.'}), 429
    data = request.get_json() or {}
    token = str(data.get('token', '')).strip()
    if not token:
        return jsonify({'error': 'Token inválido'}), 400
    import re
    if not re.match(r'^ExponentPushToken\[.+\]$', token):
        return jsonify({'error': 'Formato de token inválido'}), 400
    user.push_token = token
    db.session.commit()
    return jsonify({'ok': True})



# ── /api/auth/logout ──────────────────────────────────────────────────────────
@app.route('/api/auth/logout', methods=['POST'])
@jwt_required
def logout():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    revoke_user_tokens(user.id)
    db.session.commit()
    return jsonify({'ok': True})


# ── /api/auth/refresh ──────────────────────────────────────────────────────────
@app.route('/api/auth/refresh', methods=['POST'])
@jwt_required
def refresh_token():
    """Renova o token JWT — chamado silenciosamente pelo app quando expira em < 2 dias."""
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    payload = current_token_payload()
    if payload.get('impersonated_by'):
        return jsonify({'error': 'Tokens de impersonação não podem ser renovados.'}), 403
    return jsonify({'token': make_token(user.id, is_admin=user.is_admin)})

# ── Blueprints ─────────────────────────────────────────────────────────────────
from routes.entries import entries_bp
from routes.parts   import parts_bp
from routes.gastos  import gastos_bp
from routes.goals   import goals_bp
from routes.admin   import admin_bp
from routes.ocr     import ocr_bp
from routes.maintenance import maintenance_bp
from routes.support import support_bp

app.register_blueprint(entries_bp,     url_prefix='/api/entries')
app.register_blueprint(parts_bp,       url_prefix='/api/parts')
app.register_blueprint(gastos_bp,      url_prefix='/api/gastos')
app.register_blueprint(goals_bp,       url_prefix='/api/goals')
app.register_blueprint(ocr_bp,         url_prefix='/api/ocr')
app.register_blueprint(admin_bp)
app.register_blueprint(support_bp)
app.register_blueprint(maintenance_bp, url_prefix='/api/maintenance')

try:
    from routes.subscription import subscription_bp
    app.register_blueprint(subscription_bp)
except Exception as e:
    app.logger.warning(f'subscription_bp nao carregado: {e}')

# (Migrações Automáticas Hardcoded removidas em favor do Alembic / Flask-Migrate)
# Para atualizar o banco: flask db migrate -m "..." && flask db upgrade



# ── Job de expiração de planos ─────────────────────────────────────────────────
@celery_app.task(name="app.expire_subscriptions_task")
def expire_subscriptions_task():
    try:
        from datetime import datetime, timezone
        from models import Subscription
        # Usa datetime (não date) para compatibilidade com a coluna DateTime do banco
        now = datetime.now(timezone.utc)
        expired = Subscription.query.filter(
            Subscription.plan == 'pro',
            Subscription.status.in_(['trial', 'active']),
            Subscription.status != 'lifetime',
            Subscription.expiry_date < now,
        ).all()
        for sub in expired:
            sub.status = 'expired'
            app.logger.info(f'Plano expirado: user_id={sub.user_id}')
        if expired:
            db.session.commit()
    except Exception as e:
        app.logger.error(f'expire_subscriptions error: {e}')

# ── Lista de Espera ─────────────────────────────────────────────────────────────
@app.route('/api/waitlist/count')
def waitlist_count():
    count = Waitlist.query.count()
    return jsonify({'count': count})

@app.route('/api/waitlist', methods=['POST'])
def waitlist_signup():
    data     = request.get_json() or {}
    name     = (data.get('name') or '').strip()
    email    = (data.get('email') or '').strip().lower()
    platform = (data.get('platform') or '').strip()

    if not name or not email:
        return jsonify({'error': 'Nome e email sao obrigatorios.'}), 400

    if Waitlist.query.filter_by(email=email).first():
        return jsonify({'error': 'Este email ja esta na lista.'}), 409

    entry = Waitlist(
        name=name,
        email=email,
        platform=platform,
        ip=_get_real_ip()
    )
    db.session.add(entry)
    db.session.commit()
    return jsonify({'ok': True, 'message': 'Cadastro realizado com sucesso!'}), 201


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))

# Rota /api/admin/migrate removida — migrations rodam automaticamente no startup
