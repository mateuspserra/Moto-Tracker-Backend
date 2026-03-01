"""
models.py — Modelos do banco de dados (SQLAlchemy)

Tabelas:
  User   → usuários cadastrados (email/senha ou Google OAuth)
  Entry  → registros diários de corridas
  Part   → peças monitoradas para manutenção
  Troca  → histórico de trocas de cada peça
  Gasto  → abastecimentos de gasolina
"""

from flask_sqlalchemy import SQLAlchemy
from datetime import date
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


# ── Usuários ───────────────────────────────────────────────────────────────────
class User(db.Model):
    __tablename__ = 'users'

    id           = db.Column(db.Integer, primary_key=True)
    email        = db.Column(db.String(200), unique=True, nullable=False)
    name         = db.Column(db.String(200), default='')
    password_hash= db.Column(db.String(256), nullable=True)   # None = login Google
    google_id    = db.Column(db.String(200), nullable=True, unique=True)
    is_admin     = db.Column(db.Boolean, default=False)
    created_at   = db.Column(db.DateTime, server_default=db.func.now())

    entries = db.relationship('Entry', backref='user', lazy=True, cascade='all, delete-orphan')
    parts   = db.relationship('Part',  backref='user', lazy=True, cascade='all, delete-orphan')
    gastos  = db.relationship('Gasto', backref='user', lazy=True, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            'id':       self.id,
            'email':    self.email,
            'name':     self.name,
            'is_admin': self.is_admin,
        }


# ── Registros de corridas ──────────────────────────────────────────────────────
class Entry(db.Model):
    __tablename__ = 'entries'

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    date       = db.Column(db.String(10), nullable=False)
    valor      = db.Column(db.Float, nullable=False)
    km         = db.Column(db.Float, default=0)
    trip       = db.Column(db.Float, default=0)
    created_at = db.Column(db.DateTime, server_default=db.func.now())

    def to_dict(self):
        return {
            'id':    str(self.id),
            'date':  self.date,
            'valor': self.valor,
            'km':    self.km,
            'trip':  self.trip,
        }


# ── Peças de manutenção ────────────────────────────────────────────────────────
class Part(db.Model):
    __tablename__ = 'parts'

    id          = db.Column(db.Integer, primary_key=True)
    user_id     = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    name        = db.Column(db.String(100), nullable=False)
    base_km     = db.Column(db.Float, nullable=False)
    interval    = db.Column(db.Float, nullable=False)
    warn_pct    = db.Column(db.Integer, default=20)
    added_date  = db.Column(db.String(10), nullable=False)
    created_at  = db.Column(db.DateTime, server_default=db.func.now())

    trocas = db.relationship('Troca', backref='part', lazy=True,
                              cascade='all, delete-orphan',
                              order_by='Troca.date')

    def to_dict(self):
        return {
            'id':        str(self.id),
            'name':      self.name,
            'baseKm':    self.base_km,
            'interval':  self.interval,
            'warnPct':   self.warn_pct,
            'addedDate': self.added_date,
            'history':   [t.to_dict() for t in self.trocas],
        }


# ── Histórico de trocas ────────────────────────────────────────────────────────
class Troca(db.Model):
    __tablename__ = 'trocas'

    id      = db.Column(db.Integer, primary_key=True)
    part_id = db.Column(db.Integer, db.ForeignKey('parts.id'), nullable=False)
    date    = db.Column(db.String(10), nullable=False)
    km      = db.Column(db.Float, nullable=False)

    def to_dict(self):
        return {'date': self.date, 'km': self.km}


# ── Abastecimentos ─────────────────────────────────────────────────────────────
class Gasto(db.Model):
    __tablename__ = 'gastos'

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    date       = db.Column(db.String(10), nullable=False)
    valor      = db.Column(db.Float, nullable=False)
    litros     = db.Column(db.Float, default=0)
    km         = db.Column(db.Float, default=0)
    created_at = db.Column(db.DateTime, server_default=db.func.now())

    def to_dict(self):
        return {
            'id':     str(self.id),
            'date':   self.date,
            'valor':  self.valor,
            'litros': self.litros,
            'km':     self.km,
        }
