"""
app.py — Moto Tracker
Login via email+senha ou Google OAuth.
Dados separados por usuário. Admin vê todos.
"""

import os, secrets
from flask import Flask, render_template, redirect, url_for, request, session, jsonify

TRIAL_DAYS = int(os.environ.get('TRIAL_DAYS', '7'))
from models import db, User
from authlib.integrations.flask_client import OAuth

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'troque-esta-chave-em-producao')

# Railway usa proxy reverso — garante que Flask reconhece HTTPS corretamente
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# ── Banco de dados ─────────────────────────────────────────────────────────────
DATABASE_URL = os.environ.get('DATABASE_URL', 'sqlite:///dev.db')
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql+psycopg://', 1)
elif DATABASE_URL.startswith('postgresql://'):
    DATABASE_URL = DATABASE_URL.replace('postgresql://', 'postgresql+psycopg://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

# ── Admin fixo ────────────────────────────────────────────────────────────────
# Email do admin definido via variável de ambiente ADMIN_EMAIL
ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', '').strip().lower()

# ── Google OAuth ───────────────────────────────────────────────────────────────
oauth = OAuth(app)
google = oauth.register(
    name='google',
    client_id=os.environ.get('GOOGLE_CLIENT_ID'),
    client_secret=os.environ.get('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'},
)

# ── Helpers de sessão ──────────────────────────────────────────────────────────
def current_user():
    uid = session.get('user_id')
    if uid:
        return User.query.get(uid)
    return None

def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('user_id'):
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        user = current_user()
        if not user or not user.is_admin:
            return jsonify({'error': 'Acesso negado'}), 403
        return f(*args, **kwargs)
    return decorated

def pro_required(f):
    """Bloqueia endpoint para usuários sem plano Pro ativo."""
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify({'error': 'Não autenticado'}), 401
        sub = user.subscription
        if not sub or not sub.is_pro:
            return jsonify({'error': 'Recurso disponível apenas no plano Pro', 'upgrade': True}), 403
        return f(*args, **kwargs)
    return decorated

# ── Autenticação ───────────────────────────────────────────────────────────────
@app.before_request
def check_auth():
    public = ['login', 'register', 'google_login', 'google_callback', 'forgot', 'reset_password', 'static']
    if request.endpoint in public:
        return
    if not session.get('user_id'):
        return redirect(url_for('login'))

# LOGIN com email+senha
@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        email    = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        user = User.query.filter_by(email=email).first()
        if user and user.password_hash and user.check_password(password):
            session['user_id'] = user.id
            return redirect(url_for('index'))
        error = 'Email ou senha incorretos'
    return render_template('login.html', error=error)

# CADASTRO com email+senha
@app.route('/register', methods=['GET', 'POST'])
def register():
    error = None
    if request.method == 'POST':
        email    = request.form.get('email', '').strip().lower()
        name     = request.form.get('name', '').strip()
        password = request.form.get('password', '')
        if not email or not password or len(password) < 6:
            error = 'Preencha todos os campos (senha mínimo 6 caracteres)'
        elif User.query.filter_by(email=email).first():
            error = 'Este email já está cadastrado'
        else:
            is_admin = (ADMIN_EMAIL and email == ADMIN_EMAIL)
            user = User(email=email, name=name, is_admin=is_admin)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            session['user_id'] = user.id
            return redirect(url_for('index'))
    return render_template('register.html', error=error)

# LOGIN com Google
@app.route('/login/google')
def google_login():
    redirect_uri = url_for('google_callback', _external=True, _scheme='https')
    return google.authorize_redirect(redirect_uri)

@app.route('/login/google/callback')
def google_callback():
    try:
        token = google.authorize_access_token()
    except Exception as e:
        return redirect(url_for('login') + '?error=google')
    info = token.get('userinfo')
    if not info:
        info = google.userinfo()
    if not info:
        return redirect(url_for('login'))

    email     = info.get('email', '').lower()
    google_id = info.get('sub')
    name      = info.get('name', '')

    user = User.query.filter_by(email=email).first()
    if not user:
        # Cria conta automaticamente via Google
        is_admin = (ADMIN_EMAIL and email == ADMIN_EMAIL)
        user = User(email=email, name=name, google_id=google_id, is_admin=is_admin)
        db.session.add(user)
        db.session.commit()
    elif not user.google_id:
        user.google_id = google_id
        db.session.commit()

    # Garante que o email admin sempre tenha permissão admin
    if ADMIN_EMAIL and user.email == ADMIN_EMAIL and not user.is_admin:
        user.is_admin = True
        db.session.commit()

    session['user_id'] = user.id
    return redirect(url_for('index'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── Página principal ───────────────────────────────────────────────────────────
@app.route('/')
def index():
    user = current_user()
    return render_template('index.html', user=user)

# ── API: info do usuário atual ─────────────────────────────────────────────────
@app.route('/api/me')
def api_me():
    user = current_user()
    if not user:
        return jsonify({'error': 'não autenticado'}), 401
    data = user.to_dict()
    # Inclui info do plano
    from models import Subscription
    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    data['subscription'] = sub.to_dict()
    data['trial_days'] = TRIAL_DAYS
    return jsonify(data)

# ── API Admin: lista todos usuários ───────────────────────────────────────────
@app.route('/api/admin/users')
def api_admin_users():
    user = current_user()
    if not user or not user.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403
    users = User.query.order_by(User.created_at).all()
    return jsonify([u.to_dict() for u in users])

# ── Recuperação de senha ──────────────────────────────────────────────────────
@app.route('/forgot', methods=['GET', 'POST'])
def forgot():
    msg = None
    error = None
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        user  = User.query.filter_by(email=email).first()
        if user and user.password_hash:
            # Gera token temporário e salva na sessão (simplificado)
            token = secrets.token_urlsafe(32)
            session[f'reset_{token}'] = email
            reset_url = url_for('reset_password', token=token, _external=True)
            # Em produção: enviar por email. Por ora mostra o link direto.
            msg = f'Link de redefinição gerado. Em produção seria enviado por email.'
            session['reset_link'] = reset_url
        else:
            # Não revelamos se o email existe ou não (segurança)
            msg = 'Se este email estiver cadastrado, você receberá as instruções.'
    return render_template('forgot.html', msg=msg, error=error)

@app.route('/reset/<token>', methods=['GET', 'POST'])
def reset_password(token):
    email = session.get(f'reset_{token}')
    if not email:
        return redirect(url_for('login'))
    error = None
    if request.method == 'POST':
        password = request.form.get('password','')
        confirm  = request.form.get('confirm','')
        if len(password) < 6:
            error = 'Senha deve ter pelo menos 6 caracteres'
        elif password != confirm:
            error = 'As senhas não coincidem'
        else:
            user = User.query.filter_by(email=email).first()
            if user:
                user.set_password(password)
                db.session.commit()
                session.pop(f'reset_{token}', None)
                return redirect(url_for('login'))
    return render_template('reset_password.html', token=token, error=error, email=email)

# ── Página Admin ──────────────────────────────────────────────────────────────
@app.route('/admin')
def admin_page():
    user = current_user()
    if not user or not user.is_admin:
        return redirect(url_for('index'))
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template('admin.html', users=users, current=user)

# ── Blueprints ─────────────────────────────────────────────────────────────────
from routes.entries      import entries_bp
from routes.parts        import parts_bp
from routes.gastos       import gastos_bp
from routes.subscription import subscription_bp

app.register_blueprint(entries_bp,      url_prefix='/api/entries')
app.register_blueprint(parts_bp,        url_prefix='/api/parts')
app.register_blueprint(gastos_bp,       url_prefix='/api/gastos')
app.register_blueprint(subscription_bp)

# ── Criar tabelas ──────────────────────────────────────────────────────────────
with app.app_context():
    db.create_all()

if __name__ == '__main__':
    debug = os.environ.get('FLASK_ENV') != 'production'
    app.run(debug=debug, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
