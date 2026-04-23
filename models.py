from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timezone, date as date_type


def _to_date_str(val) -> str:
    """Converte um valor de coluna de data para string ISO AAAA-MM-DD de forma segura.

    Aceita tanto objetos datetime.date (colunas db.Date após a migração)
    quanto strings Python (colunas VARCHAR que ainda não foram migradas),
    garantindo que to_dict() funcione em ambos os cenários sem levantar
    AttributeError.
    """
    if val is None:
        return ''
    if isinstance(val, str):
        return val          # já é string — banco ainda usa VARCHAR(10)
    if isinstance(val, date_type):
        return val.isoformat()
    # fallback genérico
    try:
        return val.isoformat()
    except AttributeError:
        return str(val)


def _mask_email(value: str) -> str:
    raw = str(value or '').strip()
    if not raw:
        return ''
    local, sep, domain = raw.partition('@')
    if not sep:
        return raw[:2] + '***' if len(raw) > 2 else raw[:1] + '***'
    visible_local = local[:2] if len(local) > 2 else local[:1]
    return f'{visible_local}***@{domain}'


def _mask_ip(value: str) -> str:
    raw = str(value or '').strip()
    if not raw:
        return ''
    if '.' in raw and ':' not in raw:
        parts = raw.split('.')
        if len(parts) == 4 and all(part.isdigit() for part in parts):
            return f'{parts[0]}.{parts[1]}.x.x'
    if ':' in raw:
        parts = [part for part in raw.split(':') if part]
        if parts:
            return ':'.join(parts[:2]) + ':*'
    return 'masked'


db = SQLAlchemy()


class User(db.Model):
    __tablename__ = 'users'

    id            = db.Column(db.Integer, primary_key=True)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    name          = db.Column(db.String(120), nullable=False, default='')
    password_hash = db.Column(db.String(256))
    is_admin             = db.Column(db.Boolean, default=False)
    auth_provider        = db.Column(db.String(20), nullable=False, default='email')
    google_sub           = db.Column(db.String(180), unique=True, nullable=True, index=True)
    google_email         = db.Column(db.String(180), nullable=True)
    google_linked        = db.Column(db.Boolean, default=False)
    reset_token          = db.Column(db.String(128), nullable=True)
    reset_token_expires  = db.Column(db.DateTime, nullable=True)
    push_token           = db.Column(db.String(200), nullable=True)
    created_at    = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    entries      = db.relationship('Entry',        backref='user', lazy=True, cascade='all, delete-orphan')
    parts        = db.relationship('Part',         backref='user', lazy=True, cascade='all, delete-orphan')
    gastos       = db.relationship('Gasto',        backref='user', lazy=True, cascade='all, delete-orphan')
    subscription = db.relationship('Subscription', backref='user', uselist=False, cascade='all, delete-orphan')
    goal         = db.relationship('Goal', backref='user', uselist=False, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def public_id(self):
        """ID legível para painel admin e suporte. Ex: MT-00142"""
        return f'MT-{self.id:05d}'

    def to_dict(self):
        return {
            'id':        self.id,
            'public_id': self.public_id,
            'email':     self.email,
            'name':      self.name,
            'is_admin':  self.is_admin,
            'auth_provider': self.auth_provider or 'email',
            'google_linked': bool(self.google_linked),
            'google_email': self.google_email,
        }


class Entry(db.Model):
    __tablename__ = 'entries'

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    date       = db.Column(db.Date, nullable=False)
    trip       = db.Column(db.Float, default=0.0)
    valor      = db.Column(db.Float, default=0.0)
    note       = db.Column(db.String(300), default='')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':    self.id,
            'date':  _to_date_str(self.date),
            'trip':  self.trip,
            'valor': self.valor,
            'note':  self.note,
        }


class Part(db.Model):
    __tablename__ = 'parts'

    id              = db.Column(db.Integer, primary_key=True)
    user_id         = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    name            = db.Column(db.String(120), nullable=False)
    interval_km     = db.Column(db.Float, default=0.0)
    last_troca_km   = db.Column(db.Float, default=0.0)
    km_app_at_troca = db.Column(db.Float, default=0.0)
    warn_pct        = db.Column(db.Integer, default=20)
    last_troca_date = db.Column(db.Date, nullable=True)
    note            = db.Column(db.String(300), default='')
    created_at      = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':               self.id,
            'name':             self.name,
            'interval_km':      self.interval_km,
            'last_troca_km':    self.last_troca_km,
            'km_app_at_troca':  self.km_app_at_troca,
            'warn_pct':         self.warn_pct,
            'last_troca_date':  _to_date_str(self.last_troca_date),
            'note':             self.note,
        }


class Gasto(db.Model):
    __tablename__ = 'gastos'

    id          = db.Column(db.Integer, primary_key=True)
    user_id     = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    date        = db.Column(db.Date, nullable=False)
    valor       = db.Column(db.Float, default=0.0)
    litros      = db.Column(db.Float, default=0.0)
    km_odometro = db.Column(db.Float, default=0.0)
    created_at  = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':     self.id,
            'date':   _to_date_str(self.date),
            'valor':  self.valor,
            'litros': self.litros,
            'km':     self.km_odometro,
        }


class Subscription(db.Model):
    __tablename__ = 'subscriptions'

    id                  = db.Column(db.Integer, primary_key=True)
    user_id             = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True)
    plan                = db.Column(db.String(30), default='free')
    status              = db.Column(db.String(30), default='free')
    expiry_date         = db.Column(db.DateTime, nullable=True, index=True)
    mp_subscription_id  = db.Column(db.String(120), nullable=True)
    mp_payer_email      = db.Column(db.String(120), nullable=True)
    billing_provider    = db.Column(db.String(40), nullable=True)
    billing_product_id  = db.Column(db.String(120), nullable=True)
    billing_purchase_token = db.Column(db.String(255), nullable=True)
    billing_order_id    = db.Column(db.String(120), nullable=True)
    billing_auto_renewing = db.Column(db.Boolean, default=False)
    last_payment_date   = db.Column(db.Date, nullable=True)
    created_at          = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'plan':               self.plan,
            'status':             self.status,
            'expires_at':         self.expiry_date.isoformat() if self.expiry_date else None,
            'mp_subscription_id': self.mp_subscription_id,
            'billing_provider':   self.billing_provider,
            'billing_product_id': self.billing_product_id,
            'billing_auto_renewing': bool(self.billing_auto_renewing),
        }

class Goal(db.Model):
    __tablename__ = 'goals'

    id          = db.Column(db.Integer, primary_key=True)
    user_id     = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True)
    meta_dia    = db.Column(db.Float, default=0.0)
    meta_semana = db.Column(db.Float, default=0.0)
    created_at  = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'meta_dia':    self.meta_dia,
            'meta_semana': self.meta_semana,
        }

class MaintenanceLog(db.Model):
    """Histórico de trocas de peças — cada troca registrada vira uma linha aqui."""
    __tablename__ = 'maintenance_logs'

    id            = db.Column(db.Integer, primary_key=True)
    user_id       = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    part_id       = db.Column(db.Integer, db.ForeignKey('parts.id'), nullable=True)
    part_name     = db.Column(db.String(120), nullable=False, default='')
    km_odometro   = db.Column(db.Float, default=0.0)
    km_rodado     = db.Column(db.Float, default=0.0)
    custo         = db.Column(db.Float, default=0.0)
    note          = db.Column(db.String(300), default='')
    date          = db.Column(db.Date, nullable=False)
    created_at    = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':          self.id,
            'part_id':     self.part_id,
            'part_name':   self.part_name,
            'km_odometro': self.km_odometro,
            'km_rodado':   self.km_rodado,
            'custo':       self.custo,
            'note':        self.note,
            'date':        _to_date_str(self.date),
        }


class DeviceTrial(db.Model):
    """
    Registra quais device_ids já utilizaram o trial gratuito de 7 dias.
    Um dispositivo só pode ter um trial, independente de quantas contas criar.
    """
    __tablename__ = 'device_trials'

    id         = db.Column(db.Integer, primary_key=True)
    device_id  = db.Column(db.String(200), unique=True, nullable=False, index=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    used_at    = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class AdminLog(db.Model):
    """Registra cada ação feita por um admin no painel."""
    __tablename__ = 'admin_logs'

    id         = db.Column(db.Integer, primary_key=True)
    admin_id   = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    action     = db.Column(db.String(60), nullable=False)   # 'ban','unban','activate_pro','revoke','delete','maintenance_on','maintenance_off','push_sent','impersonate'
    target_id  = db.Column(db.Integer, nullable=True)       # user_id alvo (se aplicável)
    detail     = db.Column(db.String(400), default='')      # detalhes legíveis
    ip         = db.Column(db.String(60), default='')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)

    def to_dict(self):
        return {
            'id':         self.id,
            'admin_id':   self.admin_id,
            'action':     self.action,
            'target_id':  self.target_id,
            'detail':     self.detail,
            'ip':         _mask_ip(self.ip),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class AppConfig(db.Model):
    """Configurações do app editáveis pelo painel (chave-valor)."""
    __tablename__ = 'app_config'

    key        = db.Column(db.String(80), primary_key=True)
    value      = db.Column(db.Text, default='')
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {'key': self.key, 'value': self.value}


class Waitlist(db.Model):
    """Lista de espera do app."""
    __tablename__ = 'waitlist'

    id         = db.Column(db.Integer, primary_key=True)
    name       = db.Column(db.String(120), nullable=False)
    email      = db.Column(db.String(180), unique=True, nullable=False)
    platform   = db.Column(db.String(80), default='')   # iFood, Uber, Rappi, etc
    ip         = db.Column(db.String(60), default='')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':         self.id,
            'name':       self.name,
            'email':      self.email,
            'platform':   self.platform,
            'ip':         _mask_ip(self.ip),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


# ── ROUND 8: RECEITAS, CUPONS E SUPORTE ─────────────────────────────────────

class Coupon(db.Model):
    """Gerenciamento de códigos de desconto para Assinaturas."""
    __tablename__ = 'coupons'

    id           = db.Column(db.Integer, primary_key=True)
    code         = db.Column(db.String(50), unique=True, nullable=False, index=True)
    discount_pct = db.Column(db.Integer, default=0) # 0 a 100
    max_uses     = db.Column(db.Integer, default=0) # 0 = Ilimitado
    used_count   = db.Column(db.Integer, default=0)
    expires_at   = db.Column(db.DateTime, nullable=True)
    active       = db.Column(db.Boolean, default=True)
    created_at   = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':           self.id,
            'code':         self.code,
            'discount_pct': self.discount_pct,
            'max_uses':     self.max_uses,
            'used_count':   self.used_count,
            'expires_at':   self.expires_at.isoformat() if self.expires_at else None,
            'active':       self.active,
            'created_at':   self.created_at.isoformat() if self.created_at else None,
        }


class EmailCampaign(db.Model):
    """Templates configuráveis para Automação/Drip Campaigns."""
    __tablename__ = 'email_campaigns'

    id           = db.Column(db.Integer, primary_key=True)
    trigger_type = db.Column(db.String(80), unique=True, nullable=False) # Ex: 'trial_ending', 'churn_winback'
    subject      = db.Column(db.String(200), nullable=False)
    body_html    = db.Column(db.Text, nullable=False)
    active       = db.Column(db.Boolean, default=True)
    updated_at   = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':           self.id,
            'trigger_type': self.trigger_type,
            'subject':      self.subject,
            'body_html':    self.body_html,
            'active':       self.active,
        }


class SupportTicket(db.Model):
    """Inbox interno de tickets criados pelos usuários no App."""
    __tablename__ = 'support_tickets'

    id          = db.Column(db.Integer, primary_key=True)
    user_id     = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    subject     = db.Column(db.String(250), nullable=False)
    status      = db.Column(db.String(20), default='open', index=True) # open, replied, closed
    device_info = db.Column(db.String(200), default='')
    created_at  = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at  = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    user        = db.relationship('User', backref=db.backref('tickets', lazy=True, cascade='all, delete-orphan'))
    messages    = db.relationship('TicketMessage', backref='ticket', lazy=True, cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id':          self.id,
            'user_id':     self.user_id,
            'user_name':   self.user.name if self.user else '',
            'public_id':   self.user.public_id if self.user else '',
            'user_email':  self.user.email if self.user else '',
            'subject':     self.subject,
            'status':      self.status,
            'device_info': self.device_info,
            'created_at':  self.created_at.isoformat() if self.created_at else None,
            'updated_at':  self.updated_at.isoformat() if self.updated_at else None,
            'msg_count':   len(self.messages),
        }


class TicketMessage(db.Model):
    """As interações de um chamado no Suporte."""
    __tablename__ = 'ticket_messages'

    id         = db.Column(db.Integer, primary_key=True)
    ticket_id  = db.Column(db.Integer, db.ForeignKey('support_tickets.id'), nullable=False)
    sender     = db.Column(db.String(30), nullable=False) # 'user' ou 'admin'
    message    = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            'id':         self.id,
            'ticket_id':  self.ticket_id,
            'sender':     self.sender,
            'message':    self.message,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


# RateLimit foi removido — rate limiting agora usa Redis (INCR + EXPIRE).
# Execute: DROP TABLE IF EXISTS rate_limits; para limpar o banco de produção.
