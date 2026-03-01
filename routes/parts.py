"""
routes/parts.py — API de manutenção de peças

GET    /api/parts              → lista todas as peças com histórico
POST   /api/parts              → cria nova peça
PUT    /api/parts/<id>         → edita peça (nome, intervalo, warnPct, baseKm)
DELETE /api/parts/<id>         → remove peça
POST   /api/parts/<id>/troca   → registra troca (atualiza baseKm + salva histórico)
"""

from flask import Blueprint, jsonify, request
from models import db, Part, Troca
from datetime import date

parts_bp = Blueprint('parts', __name__)


@parts_bp.route('', methods=['GET'])
def get_parts():
    """Retorna todas as peças com seu histórico de trocas."""
    parts = Part.query.order_by(Part.created_at).all()
    return jsonify([p.to_dict() for p in parts])


@parts_bp.route('', methods=['POST'])
def add_part():
    """
    Cria nova peça para monitoramento.
    Body JSON: { name, baseKm, interval, warnPct }
    """
    data       = request.get_json()
    name       = data.get('name', '').strip()
    base_km    = float(data.get('baseKm', 0))
    interval   = float(data.get('interval', 0))
    warn_pct   = int(data.get('warnPct', 20))
    today      = date.today().isoformat()

    if not name or interval < 100:
        return jsonify({'error': 'Dados inválidos'}), 400

    part = Part(
        name=name,
        base_km=base_km,
        interval=interval,
        warn_pct=warn_pct,
        added_date=today,
    )
    db.session.add(part)
    db.session.flush()  # gera o ID antes de criar a troca

    # Registra troca inicial no histórico
    if base_km > 0:
        troca = Troca(part_id=part.id, date=today, km=base_km)
        db.session.add(troca)

    db.session.commit()
    return jsonify(part.to_dict()), 201


@parts_bp.route('/<int:part_id>', methods=['PUT'])
def update_part(part_id):
    """
    Atualiza dados de uma peça existente.
    Body JSON: { name?, baseKm?, interval?, warnPct? }
    """
    part = Part.query.get_or_404(part_id)
    data = request.get_json()

    if 'name'     in data: part.name     = data['name'].strip()
    if 'baseKm'   in data: part.base_km  = float(data['baseKm'])
    if 'interval' in data: part.interval = float(data['interval'])
    if 'warnPct'  in data: part.warn_pct = int(data['warnPct'])

    db.session.commit()
    return jsonify(part.to_dict())


@parts_bp.route('/<int:part_id>', methods=['DELETE'])
def delete_part(part_id):
    """Remove peça e seu histórico de trocas (cascade)."""
    part = Part.query.get_or_404(part_id)
    db.session.delete(part)
    db.session.commit()
    return jsonify({'ok': True})


@parts_bp.route('/<int:part_id>/troca', methods=['POST'])
def registrar_troca(part_id):
    """
    Registra uma nova troca de peça.
    Atualiza base_km e added_date para zerar o contador.
    Body JSON: { km }  ← odômetro atual da moto
    """
    part = Part.query.get_or_404(part_id)
    data = request.get_json()
    km   = float(data.get('km', 0))
    today = date.today().isoformat()

    if km <= 0:
        return jsonify({'error': 'KM inválido'}), 400

    # Salva no histórico
    troca = Troca(part_id=part.id, date=today, km=km)
    db.session.add(troca)

    # Reseta o contador da peça
    part.base_km    = km
    part.added_date = today

    db.session.commit()
    return jsonify(part.to_dict())
