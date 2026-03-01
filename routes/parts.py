from flask import Blueprint, jsonify, request, session
from models import db, Part, Troca, User
from datetime import date

parts_bp = Blueprint('parts', __name__)

def get_uid():
    return session.get('user_id')

def is_admin():
    u = User.query.get(get_uid())
    return u and u.is_admin

@parts_bp.route('', methods=['GET'])
def get_parts():
    uid = get_uid()
    target = request.args.get('user_id', type=int)
    if is_admin() and target:
        parts = Part.query.filter_by(user_id=target).order_by(Part.created_at).all()
    else:
        parts = Part.query.filter_by(user_id=uid).order_by(Part.created_at).all()
    return jsonify([p.to_dict() for p in parts])

@parts_bp.route('', methods=['POST'])
def add_part():
    uid      = get_uid()
    data     = request.get_json()
    name     = data.get('name', '').strip()
    base_km  = float(data.get('baseKm', 0))
    interval = float(data.get('interval', 0))
    warn_pct = int(data.get('warnPct', 20))
    today    = date.today().isoformat()
    if not name or interval < 100:
        return jsonify({'error': 'Dados inválidos'}), 400
    part = Part(user_id=uid, name=name, base_km=base_km,
                interval=interval, warn_pct=warn_pct, added_date=today)
    db.session.add(part)
    db.session.flush()
    if base_km > 0:
        db.session.add(Troca(part_id=part.id, date=today, km=base_km))
    db.session.commit()
    return jsonify(part.to_dict()), 201

@parts_bp.route('/<int:part_id>', methods=['PUT'])
def update_part(part_id):
    uid  = get_uid()
    part = Part.query.get_or_404(part_id)
    if part.user_id != uid and not is_admin():
        return jsonify({'error': 'Acesso negado'}), 403
    data = request.get_json()
    if 'name'     in data: part.name     = data['name'].strip()
    if 'baseKm'   in data: part.base_km  = float(data['baseKm'])
    if 'interval' in data: part.interval = float(data['interval'])
    if 'warnPct'  in data: part.warn_pct = int(data['warnPct'])
    db.session.commit()
    return jsonify(part.to_dict())

@parts_bp.route('/<int:part_id>', methods=['DELETE'])
def delete_part(part_id):
    uid  = get_uid()
    part = Part.query.get_or_404(part_id)
    if part.user_id != uid and not is_admin():
        return jsonify({'error': 'Acesso negado'}), 403
    db.session.delete(part)
    db.session.commit()
    return jsonify({'ok': True})

@parts_bp.route('/<int:part_id>/troca', methods=['POST'])
def registrar_troca(part_id):
    uid  = get_uid()
    part = Part.query.get_or_404(part_id)
    if part.user_id != uid and not is_admin():
        return jsonify({'error': 'Acesso negado'}), 403
    data  = request.get_json()
    km    = float(data.get('km', 0))
    today = date.today().isoformat()
    if km <= 0:
        return jsonify({'error': 'KM inválido'}), 400
    db.session.add(Troca(part_id=part.id, date=today, km=km))
    part.base_km    = km
    part.added_date = today
    db.session.commit()
    return jsonify(part.to_dict())
