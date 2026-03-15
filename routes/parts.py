from flask import Blueprint, request, jsonify
from models import db, Part, MaintenanceLog
from auth import jwt_required, current_user
from datetime import date as date_type

parts_bp = Blueprint('parts', __name__)


@parts_bp.route('', methods=['GET'])
@jwt_required
def list_parts():
    user  = current_user()
    parts = Part.query.filter_by(user_id=user.id).order_by(Part.id.asc()).all()
    return jsonify([p.to_dict() for p in parts])


@parts_bp.route('', methods=['POST'])
@jwt_required
def create_part():
    user = current_user()
    data = request.get_json() or {}
    part = Part(
        user_id         = user.id,
        name            = data.get('name', ''),
        interval_km     = float(data.get('interval_km', 0)),
        last_troca_km   = float(data.get('last_troca_km', 0)),
        km_app_at_troca = float(data.get('km_app_at_troca', 0)),
        warn_pct        = int(data.get('warn_pct', 20)),
        last_troca_date = data.get('last_troca_date', ''),
        note            = data.get('note', ''),
    )
    db.session.add(part)
    db.session.commit()
    return jsonify(part.to_dict()), 201


@parts_bp.route('/<int:part_id>', methods=['PUT'])
@jwt_required
def update_part(part_id):
    user = current_user()
    part = Part.query.filter_by(id=part_id, user_id=user.id).first()
    if not part:
        return jsonify({'error': 'Peça não encontrada'}), 404
    data = request.get_json() or {}
    if 'name'            in data: part.name            = data['name']
    if 'interval_km'     in data: part.interval_km     = float(data['interval_km'])
    if 'last_troca_km'   in data: part.last_troca_km   = float(data['last_troca_km'])
    if 'km_app_at_troca' in data: part.km_app_at_troca = float(data['km_app_at_troca'])
    if 'warn_pct'        in data: part.warn_pct        = int(data['warn_pct'])
    if 'last_troca_date' in data: part.last_troca_date = data['last_troca_date']
    if 'note'            in data: part.note            = data['note']
    db.session.commit()
    return jsonify(part.to_dict())


@parts_bp.route('/<int:part_id>', methods=['DELETE'])
@jwt_required
def delete_part(part_id):
    user = current_user()
    part = Part.query.filter_by(id=part_id, user_id=user.id).first()
    if not part:
        return jsonify({'error': 'Peça não encontrada'}), 404
    db.session.delete(part)
    db.session.commit()
    return jsonify({'ok': True})


@parts_bp.route('/<int:part_id>/troca', methods=['POST'])
@jwt_required
def register_troca(part_id):
    user = current_user()
    part = Part.query.filter_by(id=part_id, user_id=user.id).first()
    if not part:
        return jsonify({'error': 'Peça não encontrada'}), 404
    data            = request.get_json() or {}
    km_odometro     = float(data.get('km', 0))
    km_app_at_troca = float(data.get('km_app_at_troca', 0))
    troca_date      = data.get('date', str(date_type.today()))
    custo           = float(data.get('custo', 0))
    note            = data.get('note', '')
    km_rodado       = max(0.0, km_app_at_troca - (part.km_app_at_troca or 0))

    log = MaintenanceLog(
        user_id=user.id, part_id=part.id, part_name=part.name,
        km_odometro=km_odometro, km_rodado=km_rodado,
        custo=custo, note=note, date=troca_date,
    )
    db.session.add(log)
    part.last_troca_km   = km_odometro
    part.km_app_at_troca = km_app_at_troca
    part.last_troca_date = troca_date
    db.session.commit()
    return jsonify({'ok': True, 'part': part.to_dict(), 'log': log.to_dict()})


@parts_bp.route('/history', methods=['GET'])
@jwt_required
def maintenance_history():
    user = current_user()
    logs = (
        MaintenanceLog.query
        .filter_by(user_id=user.id)
        .order_by(MaintenanceLog.date.desc(), MaintenanceLog.id.desc())
        .all()
    )
    return jsonify([l.to_dict() for l in logs])
