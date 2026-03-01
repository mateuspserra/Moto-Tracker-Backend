"""
models.py — Modelos do banco de dados (SQLAlchemy)

Tabelas:
  Entry  → registros diários de corridas (data, valor, trip km)
  Part   → peças monitoradas para manutenção
  Troca  → histórico de trocas de cada peça
  Gasto  → abastecimentos de gasolina
"""

from flask_sqlalchemy import SQLAlchemy
from datetime import date

db = SQLAlchemy()


# ── Registros de corridas ──────────────────────────────────────────────────────
class Entry(db.Model):
    __tablename__ = 'entries'

    id         = db.Column(db.Integer, primary_key=True)
    date       = db.Column(db.String(10), nullable=False)   # YYYY-MM-DD
    valor      = db.Column(db.Float, nullable=False)         # R$ ganhos
    km         = db.Column(db.Float, default=0)              # trip do dia (= km rodados)
    trip       = db.Column(db.Float, default=0)              # mesmo valor, campo explícito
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
    name        = db.Column(db.String(100), nullable=False)
    base_km     = db.Column(db.Float, nullable=False)   # odômetro na última troca
    interval    = db.Column(db.Float, nullable=False)   # trocar a cada X km
    warn_pct    = db.Column(db.Integer, default=20)     # % de aviso antecipado
    added_date  = db.Column(db.String(10), nullable=False)  # YYYY-MM-DD
    created_at  = db.Column(db.DateTime, server_default=db.func.now())

    trocas = db.relationship('Troca', backref='part', lazy=True,
                              cascade='all, delete-orphan',
                              order_by='Troca.date')

    def to_dict(self):
        return {
            'id':         str(self.id),
            'name':       self.name,
            'baseKm':     self.base_km,
            'interval':   self.interval,
            'warnPct':    self.warn_pct,
            'addedDate':  self.added_date,
            'history':    [t.to_dict() for t in self.trocas],
        }


# ── Histórico de trocas de peças ──────────────────────────────────────────────
class Troca(db.Model):
    __tablename__ = 'trocas'

    id         = db.Column(db.Integer, primary_key=True)
    part_id    = db.Column(db.Integer, db.ForeignKey('parts.id'), nullable=False)
    date       = db.Column(db.String(10), nullable=False)   # YYYY-MM-DD
    km         = db.Column(db.Float, nullable=False)         # odômetro no momento

    def to_dict(self):
        return {
            'date': self.date,
            'km':   self.km,
        }


# ── Abastecimentos de gasolina ─────────────────────────────────────────────────
class Gasto(db.Model):
    __tablename__ = 'gastos'

    id         = db.Column(db.Integer, primary_key=True)
    date       = db.Column(db.String(10), nullable=False)   # YYYY-MM-DD
    valor      = db.Column(db.Float, nullable=False)         # R$ gasto
    litros     = db.Column(db.Float, default=0)              # litros abastecidos
    km         = db.Column(db.Float, default=0)              # odômetro no momento
    created_at = db.Column(db.DateTime, server_default=db.func.now())

    def to_dict(self):
        return {
            'id':     str(self.id),
            'date':   self.date,
            'valor':  self.valor,
            'litros': self.litros,
            'km':     self.km,
        }
