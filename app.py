"""
app.py — Ponto de entrada do 99 Moto Tracker
Configura Flask, banco de dados e registra todos os blueprints.
"""

import os
from flask import Flask, render_template, redirect, url_for, request, session
from models import db

# ── Inicialização ──────────────────────────────────────────────────────────────
app = Flask(__name__)

# Chave secreta para sessões (mude em produção via variável de ambiente)
app.secret_key = os.environ.get('SECRET_KEY', 'troque-esta-chave-em-producao')

# ── Banco de dados ─────────────────────────────────────────────────────────────
# Em desenvolvimento: SQLite local (arquivo dev.db)
# Em produção (Railway): PostgreSQL via DATABASE_URL automática
DATABASE_URL = os.environ.get('DATABASE_URL', 'sqlite:///dev.db')

# Railway injeta postgres:// mas SQLAlchemy precisa de postgresql://
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

# ── Autenticação simples ───────────────────────────────────────────────────────
# Senha definida via variável de ambiente APP_PASSWORD (padrão: 99moto)
APP_PASSWORD = os.environ.get('APP_PASSWORD', '99moto')

@app.before_request
def check_auth():
    """Redireciona para login se não estiver autenticado."""
    public_routes = ['login', 'static']
    if request.endpoint in public_routes:
        return
    if not session.get('authenticated'):
        return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        if request.form.get('password') == APP_PASSWORD:
            session['authenticated'] = True
            return redirect(url_for('index'))
        error = 'Senha incorreta'
    return render_template('login.html', error=error)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── Página principal ───────────────────────────────────────────────────────────
@app.route('/')
def index():
    return render_template('index.html')

# ── Blueprints (rotas da API) ──────────────────────────────────────────────────
from routes.entries import entries_bp
from routes.parts   import parts_bp
from routes.gastos  import gastos_bp

app.register_blueprint(entries_bp, url_prefix='/api/entries')
app.register_blueprint(parts_bp,   url_prefix='/api/parts')
app.register_blueprint(gastos_bp,  url_prefix='/api/gastos')

# ── Criar tabelas e rodar ──────────────────────────────────────────────────────
with app.app_context():
    db.create_all()

if __name__ == '__main__':
    # Debug apenas em desenvolvimento local
    debug = os.environ.get('FLASK_ENV') != 'production'
    app.run(debug=debug, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
