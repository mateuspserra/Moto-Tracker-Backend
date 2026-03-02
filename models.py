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


# ── Assinaturas (Mercado Pago) ─────────────────────────────────────────────────
class Subscription(db.Model):
    __tablename__ = 'subscriptions'

    id                  = db.Column(db.Integer, primary_key=True)
    user_id             = db.Column(db.Integer, db.ForeignKey('users.id'), unique=True, nullable=False)
    plan                = db.Column(db.String(20), default='free')   # 'free' | 'pro'
    status              = db.Column(db.String(20), default='free')   # 'free' | 'active' | 'expired' | 'cancelled'
    expiry_date         = db.Column(db.Date, nullable=True)          # None = free forever
    mp_subscription_id  = db.Column(db.String(100), nullable=True)   # ID da assinatura no MP
    mp_payer_email      = db.Column(db.String(200), nullable=True)
    last_payment_date   = db.Column(db.Date, nullable=True)
    created_at          = db.Column(db.DateTime, server_default=db.func.now())
    updated_at          = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now())

    user = db.relationship('User', backref=db.backref('subscription', uselist=False))

    @property
    def is_pro(self):
        # Admin tem acesso Pro vitalicio
        if self.user and self.user.is_admin:
            return True
        from datetime import date
        if self.status in ("active", "trial") and self.expiry_date:
            return self.expiry_date >= date.today()
        return False

    @property
    def is_trial(self):
        if self.user and self.user.is_admin:
            return False
        from datetime import date
        return self.status == "trial" and self.expiry_date and self.expiry_date >= date.today()

    @property
    def days_remaining(self):
        # Admin: -1 = vitalicio
        if self.user and self.user.is_admin:
            return -1
        from datetime import date
        if self.expiry_date:
            diff = (self.expiry_date - date.today()).days
            return max(diff, 0)
        return 0

    def to_dict(self):
        lifetime = bool(self.user and self.user.is_admin)
        return {
            "plan":           "pro" if lifetime else self.plan,
            "status":         "lifetime" if lifetime else self.status,
            "is_pro":         self.is_pro,
            "is_trial":       self.is_trial,
            "days_remaining": self.days_remaining,
            "expiry_date":    None if lifetime else (
                              self.expiry_date.isoformat() if self.expiry_date else None),
        }
