"""
app.py — Moto Tracker API (backend para app Android)
Autenticação via JWT. Sem sessão web, sem templates.
"""

import os
from flask import Flask, jsonify, request, g
from flask_cors import CORS
from models import db, User, Waitlist

app = Flask(__name__)

# ── Chaves obrigatórias — o servidor não sobe sem elas em produção ─────────────
_SECRET_KEY = os.environ.get('SECRET_KEY')
_JWT_SECRET = os.environ.get('JWT_SECRET_KEY')

if not _SECRET_KEY or _SECRET_KEY == 'troque-esta-chave-em-producao':
    if os.environ.get('FLASK_ENV') == 'production' or os.environ.get('RAILWAY_ENVIRONMENT'):
        raise RuntimeError(
            "ERRO CRÍTICO: SECRET_KEY não definida ou usando valor padrão inseguro. "
            "Defina a variável de ambiente SECRET_KEY no Railway antes de fazer deploy."
        )
    _SECRET_KEY = 'dev-only-secret-not-for-production'

if not _JWT_SECRET or _JWT_SECRET == 'jwt-troque-em-producao':
    if os.environ.get('FLASK_ENV') == 'production' or os.environ.get('RAILWAY_ENVIRONMENT'):
        raise RuntimeError(
            "ERRO CRÍTICO: JWT_SECRET_KEY não definida ou usando valor padrão inseguro. "
            "Defina a variável de ambiente JWT_SECRET_KEY no Railway antes de fazer deploy."
        )
    _JWT_SECRET = 'dev-only-jwt-not-for-production'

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

# ── Proxy fix (Railway) ────────────────────────────────────────────────────────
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
db.init_app(app)

ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', '').strip().lower()
TRIAL_DAYS  = int(os.environ.get('TRIAL_DAYS', '7'))

# ── JWT helpers ────────────────────────────────────────────────────────────────
import jwt as pyjwt
from datetime import datetime, timedelta, timezone
from functools import wraps

# ── Rate limiting persistente no banco (sobrevive a restarts) ────────────────
_RATE_LIMITS = {
    'login':    (10, 300),   # 10 tentativas por 5 minutos
    'register': (5,  3600),  # 5 tentativas por hora
    'forgot':   (5,  3600),  # 5 tentativas por hora
}

def _get_real_ip() -> str:
    """
    Retorna o IP real do cliente.
    No Railway, o IP real vem como o ÚLTIMO item do X-Forwarded-For
    (injetado pelo proxy da plataforma). Aceitar o PRIMEIRO seria
    trivialmente bypassável via spoofing.
    """
    fwd = request.headers.get('X-Forwarded-For', '').strip()
    if fwd:
        # Railway injeta o IP real no final da cadeia
        return fwd.split(',')[-1].strip()
    return request.remote_addr or 'unknown'


def _check_rate_limit(endpoint: str) -> bool:
    import time
    from sqlalchemy import text
    ip = _get_real_ip()
    max_calls, window = _RATE_LIMITS.get(endpoint, (20, 60))
    now = time.time()
    key = f"{ip}:{endpoint}"
    try:
        with db.engine.connect() as conn:
            # Remove entradas expiradas
            conn.execute(text(
                "DELETE FROM rate_limits WHERE key = :k AND ts < :exp"
            ), {"k": key, "exp": now - window})
            # Conta tentativas no período
            count = conn.execute(text(
                "SELECT COUNT(*) FROM rate_limits WHERE key = :k"
            ), {"k": key}).scalar()
            if count >= max_calls:
                conn.commit()
                return False
            # Registra nova tentativa
            conn.execute(text(
                "INSERT INTO rate_limits (key, ts) VALUES (:k, :t)"
            ), {"k": key, "t": now})
            conn.commit()
            return True
    except Exception:
        return True  # falha aberta — não bloqueia em caso de erro no banco

def make_token(user_id: int) -> str:
    payload = {
        'user_id': user_id,
        'exp': datetime.now(timezone.utc) + timedelta(days=7),
        'iat': datetime.now(timezone.utc),
    }
    return pyjwt.encode(payload, _JWT_SECRET, algorithm='HS256')

def jwt_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get('Authorization', '')
        if not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Token não fornecido'}), 401
        token = auth_header.split(' ', 1)[1]
        try:
            payload = pyjwt.decode(token, _JWT_SECRET, algorithms=['HS256'])
            g.current_user_id = payload['user_id']
            g.impersonated_by = payload.get('impersonated_by')
            if g.impersonated_by:
                app.logger.info(
                    f'[IMPERSONATE] admin_id={g.impersonated_by} agindo como user_id={g.current_user_id} '
                    f'endpoint={request.endpoint} method={request.method}'
                )
        except pyjwt.ExpiredSignatureError:
            return jsonify({'error': 'Token expirado'}), 401
        except pyjwt.InvalidTokenError:
            return jsonify({'error': 'Token inválido'}), 401
        return f(*args, **kwargs)
    return decorated

def current_user():
    uid = getattr(g, 'current_user_id', None)
    if uid:
        return User.query.get(uid)
    return None

def user_response(user):
    from models import Subscription
    sub = user.subscription
    if not sub:
        if user.is_admin:
            sub = Subscription(user_id=user.id, plan='pro', status='lifetime', expiry_date=None)
        else:
            sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    elif user.is_admin and sub.status != 'lifetime':
        sub.plan        = 'pro'
        sub.status      = 'lifetime'
        sub.expiry_date = None
        db.session.commit()
    return {
        'token': make_token(user.id),
        'user': {
            'id':        user.id,
            'public_id': user.public_id,
            'email':     user.email,
            'name':      user.name,
            'is_admin':  user.is_admin,
        },
        'subscription': sub.to_dict(),
    }

# ── Auth endpoints ─────────────────────────────────────────────────────────────


@app.route('/api/migrate-v2')
@jwt_required
def migrate_v2():
    user = current_user()
    if not user or not user.is_admin:
        return jsonify({'error': 'Acesso negado — apenas super admins'}), 403
    results = []
    try:
        from sqlalchemy import text
        with db.engine.connect() as conn:
            sqls = [
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS push_token VARCHAR(200)",
                "CREATE TABLE IF NOT EXISTS admin_logs (id SERIAL PRIMARY KEY, admin_id INTEGER REFERENCES users(id) ON DELETE SET NULL, action VARCHAR(60) NOT NULL, target_id INTEGER, detail VARCHAR(400) DEFAULT \'\', ip VARCHAR(60) DEFAULT \'\', created_at TIMESTAMP DEFAULT NOW())",
                "CREATE TABLE IF NOT EXISTS app_config (key VARCHAR(80) PRIMARY KEY, value TEXT DEFAULT \'\', updated_at TIMESTAMP DEFAULT NOW())",
                "INSERT INTO app_config (key,value) VALUES (\'maintenance_mode\',\'false\') ON CONFLICT (key) DO NOTHING",
                "INSERT INTO app_config (key,value) VALUES (\'app_version\',\'1.0.0\') ON CONFLICT (key) DO NOTHING",
                "INSERT INTO app_config (key,value) VALUES (\'min_version\',\'1.0.0\') ON CONFLICT (key) DO NOTHING",
            ]
            for sql in sqls:
                try:
                    conn.execute(text(sql))
                    results.append({'sql': sql[:50], 'ok': True})
                except Exception as e:
                    results.append({'sql': sql[:50], 'ok': False, 'err': str(e)})
            conn.commit()
        return jsonify({'ok': True, 'results': results})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/health')
def health():
    return jsonify({'ok': True, 'ts': datetime.now(timezone.utc).isoformat()})

app.add_url_rule('/health', endpoint='health_alias', view_func=health)

@app.route('/api/auth/login', methods=['POST'])
def login():
    if not _check_rate_limit('login'):
        return jsonify({'error': 'Muitas tentativas. Aguarde alguns minutos e tente novamente.'}), 429
    data     = request.get_json() or {}
    email    = data.get('email', '').strip().lower()
    password = data.get('password', '')
    if not email or not password:
        return jsonify({'error': 'Email e senha são obrigatórios'}), 400
    user = User.query.filter_by(email=email).first()
    if not user or not user.password_hash or not user.check_password(password):
        return jsonify({'error': 'Email ou senha incorretos'}), 401
    return jsonify(user_response(user))

@app.route('/api/auth/register', methods=['POST'])
def register():
    if not _check_rate_limit('register'):
        return jsonify({'error': 'Muitas tentativas. Aguarde antes de criar uma nova conta.'}), 429
    data      = request.get_json() or {}
    email     = data.get('email', '').strip().lower()
    name      = data.get('name', '').strip()
    password  = data.get('password', '')
    device_id = data.get('device_id', '').strip()

    if not email or not password or len(password) < 6:
        return jsonify({'error': 'Preencha todos os campos (senha mínimo 6 caracteres)'}), 400

    # Email único
    if User.query.filter_by(email=email).first():
        return jsonify({'error': 'Não foi possível criar a conta. Verifique os dados e tente novamente.'}), 409

    is_admin = bool(ADMIN_EMAIL and email == ADMIN_EMAIL)
    user = User(email=email, name=name, is_admin=is_admin)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()  # pega o user.id sem commit

    from models import Subscription, DeviceTrial
    from datetime import datetime, timezone, timedelta

    if is_admin:
        sub = Subscription(user_id=user.id, plan='pro', status='lifetime', expiry_date=None)
    else:
        device_already_used = bool(device_id and DeviceTrial.query.filter_by(device_id=device_id).first())

        if device_already_used:
            sub = Subscription(user_id=user.id, plan='free', status='free')
        else:
            trial_end = datetime.now(timezone.utc) + timedelta(days=TRIAL_DAYS)
            sub = Subscription(
                user_id=user.id,
                plan='pro',
                status='trial',
                expiry_date=trial_end,
            )
            if device_id:
                device_trial = DeviceTrial(device_id=device_id, user_id=user.id)
                db.session.add(device_trial)

    db.session.add(sub)
    db.session.commit()
    return jsonify(user_response(user)), 201


# ── Envio de email via Resend ──────────────────────────────────────────────────
def send_email(to_email, subject, html_body):
    api_key  = os.environ.get('RESEND_API_KEY', '')
    from_addr = os.environ.get('EMAIL_FROM', 'noreply@mototracker.app')
    if not api_key:
        app.logger.warning(f'[EMAIL] RESEND_API_KEY ausente. Para: {to_email} | {subject}')
        return False
    try:
        import urllib.request, json as _json
        payload = _json.dumps({
            'from':    from_addr,
            'to':      [to_email],
            'subject': subject,
            'html':    html_body,
        }).encode()
        req = urllib.request.Request(
            'https://api.resend.com/emails',
            data=payload,
            headers={
                'Authorization': f'Bearer {api_key}',
                'Content-Type':  'application/json',
            },
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            app.logger.info(f'[EMAIL] Enviado para {to_email}: {resp.status}')
            return True
    except Exception as e:
        app.logger.error(f'[EMAIL] Erro ao enviar para {to_email}: {e}')
        return False


@app.route('/api/auth/forgot-password', methods=['POST'])
def forgot_password():
    if not _check_rate_limit('forgot'):
        return jsonify({'error': 'Muitas tentativas. Aguarde antes de solicitar outro link.'}), 429
    data  = request.get_json() or {}
    email = data.get('email', '').strip().lower()
    if not email:
        return jsonify({'error': 'Informe o email'}), 400
    user = User.query.filter_by(email=email).first()
    if user:
        import secrets, hashlib
        token   = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(hours=2)
        user.reset_token         = hashlib.sha256(token.encode()).hexdigest()
        user.reset_token_expires = expires
        db.session.commit()
        reset_link = f"mototracker://reset-password?token={token}"
        app_url    = os.environ.get('APP_URL', 'http://localhost:5000')
        fallback_link = f"{app_url}/reset-password?token={token}"
        html = f"""
        <div style="font-family:sans-serif;max-width:480px;margin:auto;background:#111;color:#fff;padding:32px;border-radius:12px">
          <h1 style="color:#FFD100;margin-bottom:8px">🛵 Moto Tracker</h1>
          <p style="color:#999">Você solicitou a redefinição de senha.</p>
          <a href="{reset_link}" style="display:inline-block;background:#FFD100;color:#000;font-weight:900;padding:14px 28px;border-radius:8px;text-decoration:none;margin:16px 0">
            REDEFINIR SENHA NO APP
          </a>
          <p style="color:#666;font-size:12px">Se o botão acima não abrir o app, <a href="{fallback_link}" style="color:#FFD100">clique aqui</a>.</p>
          <p style="color:#666;font-size:12px">Link válido por 2 horas. Se não foi você, ignore este email.</p>
        </div>
        """
        send_email(email, "Redefinição de senha — Moto Tracker", html)
        app.logger.info(f"[RESET] link gerado para {email}")
    return jsonify({'ok': True, 'message': 'Se o email existir, você receberá o link em breve.'})


@app.route('/api/auth/reset-password', methods=['POST'])
def reset_password():
    import hashlib
    data     = request.get_json() or {}
    token    = data.get('token', '')
    password = data.get('password', '')
    if not token or len(password) < 6:
        return jsonify({'error': 'Token e nova senha são obrigatórios'}), 400
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    user = User.query.filter_by(reset_token=token_hash).first()
    if not user or not user.reset_token_expires:
        return jsonify({'error': 'Token inválido ou expirado'}), 400
    from datetime import datetime, timezone
    if datetime.now(timezone.utc) > user.reset_token_expires.replace(tzinfo=timezone.utc):
        return jsonify({'error': 'Token expirado'}), 400
    user.set_password(password)
    user.reset_token         = None
    user.reset_token_expires = None
    db.session.commit()
    return jsonify({'ok': True, 'message': 'Senha redefinida com sucesso!'})

# ── /api/me ────────────────────────────────────────────────────────────────────
@app.route('/api/me')
@jwt_required
def api_me():
    user = current_user()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    from models import Subscription
    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    data = user.to_dict()
    data['subscription'] = sub.to_dict()
    return jsonify(data)

# ── /api/summary ───────────────────────────────────────────────────────────────
@app.route('/api/summary')
@jwt_required
def api_summary():
    from models import Entry
    from sqlalchemy import func
    from datetime import date
    user  = current_user()
    today = date.today()
    mes_inicio = today.replace(day=1).isoformat()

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
    data = request.get_json() or {}
    old_password = data.get('old_password', '')
    new_password = data.get('new_password', '')
    if not user.check_password(old_password):
        return jsonify({'error': 'Senha atual incorreta'}), 400
    if len(new_password) < 6:
        return jsonify({'error': 'Nova senha deve ter ao menos 6 caracteres'}), 400
    user.set_password(new_password)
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
    return jsonify({'token': make_token(user.id)})

# ── Blueprints ─────────────────────────────────────────────────────────────────
from routes.entries import entries_bp
from routes.parts   import parts_bp
from routes.gastos  import gastos_bp
from routes.goals   import goals_bp
from routes.admin   import admin_bp
from routes.maintenance import maintenance_bp

app.register_blueprint(entries_bp,     url_prefix='/api/entries')
app.register_blueprint(parts_bp,       url_prefix='/api/parts')
app.register_blueprint(gastos_bp,      url_prefix='/api/gastos')
app.register_blueprint(goals_bp,       url_prefix='/api/goals')
app.register_blueprint(admin_bp)
app.register_blueprint(maintenance_bp, url_prefix='/api/maintenance')

try:
    from routes.subscription import subscription_bp
    app.register_blueprint(subscription_bp)
except Exception as e:
    app.logger.warning(f'subscription_bp nao carregado: {e}')

app.jwt_required  = jwt_required
app.current_user  = current_user

# ── Criar tabelas e migrar colunas novas automaticamente ──────────────────────
with app.app_context():
    db.create_all()
    try:
        from sqlalchemy import text
        with db.engine.connect() as conn:
            migrations = [
                # v1.0 — colunas de abastecimento (litros + odômetro)
                "ALTER TABLE gastos        ADD COLUMN IF NOT EXISTS litros FLOAT DEFAULT 0.0",
                "ALTER TABLE gastos        ADD COLUMN IF NOT EXISTS km_odometro FLOAT DEFAULT 0.0",
                # v1.0 — aviso percentual e km acumulado de peças
                "ALTER TABLE parts         ADD COLUMN IF NOT EXISTS warn_pct INTEGER DEFAULT 20",
                "ALTER TABLE parts         ADD COLUMN IF NOT EXISTS km_app_at_troca FLOAT DEFAULT 0.0",
                # v1.1 — reestruturação de assinaturas (expiry_date substitui expires_at)
                "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS expiry_date TIMESTAMP",
                "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS mp_subscription_id VARCHAR(120)",
                "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS mp_payer_email VARCHAR(120)",
                "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS last_payment_date DATE",
                "UPDATE subscriptions SET expiry_date = expires_at WHERE expiry_date IS NULL AND expires_at IS NOT NULL",
                "ALTER TABLE subscriptions DROP COLUMN IF EXISTS expires_at",
                # v1.1 — tabela de metas diária/semanal
                "CREATE TABLE IF NOT EXISTS goals (id SERIAL PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE CASCADE, meta_dia FLOAT DEFAULT 0.0, meta_semana FLOAT DEFAULT 0.0, created_at TIMESTAMP DEFAULT NOW())",
                # v1.2 — recuperação de senha por email
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_token VARCHAR(128)",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_token_expires TIMESTAMP",
                # v1.4 — remover índice único de nome (nomes duplicados permitidos)
                "DROP INDEX IF EXISTS uq_users_name_lower",
                # v1.3 — controle de trial por device_id
                "CREATE TABLE IF NOT EXISTS device_trials (id SERIAL PRIMARY KEY, device_id VARCHAR(200) UNIQUE NOT NULL, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, used_at TIMESTAMP DEFAULT NOW())",
                "CREATE INDEX IF NOT EXISTS idx_device_trials_device_id ON device_trials (device_id)",
                # v1.3 — rate limiting persistente (sobrevive a restarts do Railway)
                "CREATE TABLE IF NOT EXISTS rate_limits (id SERIAL PRIMARY KEY, key VARCHAR(200) NOT NULL, ts DOUBLE PRECISION NOT NULL)",
                "CREATE INDEX IF NOT EXISTS idx_rate_limits_key ON rate_limits (key)",
                # v2.0 — push token, admin logs, app config
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS push_token VARCHAR(200)",
                """CREATE TABLE IF NOT EXISTS admin_logs (
                    id SERIAL PRIMARY KEY,
                    admin_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    action VARCHAR(60) NOT NULL,
                    target_id INTEGER,
                    detail VARCHAR(400) DEFAULT '',
                    ip VARCHAR(60) DEFAULT '',
                    created_at TIMESTAMP DEFAULT NOW()
                )""",
                "CREATE INDEX IF NOT EXISTS idx_entry_user_date ON entries (user_id, date)",
                "CREATE INDEX IF NOT EXISTS idx_gasto_user_date ON gastos (user_id, date)",
                "CREATE INDEX IF NOT EXISTS idx_parts_user_id ON parts (user_id)",
                "CREATE INDEX IF NOT EXISTS idx_adminlog_created ON admin_logs (created_at DESC)",
                "CREATE INDEX IF NOT EXISTS idx_admin_logs_action ON admin_logs (action)",
                """CREATE TABLE IF NOT EXISTS app_config (
                    key VARCHAR(80) PRIMARY KEY,
                    value TEXT DEFAULT '',
                    updated_at TIMESTAMP DEFAULT NOW()
                )""",
                "INSERT INTO app_config (key, value) VALUES ('maintenance_mode', 'false') ON CONFLICT (key) DO NOTHING",
                "INSERT INTO app_config (key, value) VALUES ('maintenance_msg', 'App em manutenção. Voltamos em breve! 🔧') ON CONFLICT (key) DO NOTHING",
                "INSERT INTO app_config (key, value) VALUES ('maintenance_eta', '') ON CONFLICT (key) DO NOTHING",
                "INSERT INTO app_config (key, value) VALUES ('app_version', '1.0.0') ON CONFLICT (key) DO NOTHING",
                "INSERT INTO app_config (key, value) VALUES ('min_version', '1.0.0') ON CONFLICT (key) DO NOTHING",
            ]
            for sql in migrations:
                try:
                    conn.execute(text(sql))
                except Exception:
                    pass
            conn.commit()
    except Exception as e:
        app.logger.warning(f'Auto-migrate warning: {e}')


# ── Job de expiração de planos ─────────────────────────────────────────────────
def expire_subscriptions():
    with app.app_context():
        try:
            from datetime import datetime, timezone
            from models import Subscription
            now = datetime.now(timezone.utc).date()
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

import threading
def _start_expiry_job():
    import time
    wait = 3600
    MAX_WAIT = 3600

    while True:
        try:
            expire_subscriptions()
            wait = MAX_WAIT  # reseta ao sucesso
        except Exception as e:
            wait = min(wait * 2, MAX_WAIT)
            with app.app_context():
                app.logger.error(
                    f'[EXPIRY_JOB] Falha inesperada: {e}. Próxima tentativa em {wait}s.'
                )
        time.sleep(wait)

_expiry_thread = threading.Thread(target=_start_expiry_job, daemon=True)
_expiry_thread.start()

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
        ip=request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()
    )
    db.session.add(entry)
    db.session.commit()
    return jsonify({'ok': True, 'message': 'Cadastro realizado com sucesso!'}), 201


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))

# Rota /api/admin/migrate removida — migrations rodam automaticamente no startup
