from flask import Blueprint, request, jsonify, current_app
from models import db, Part

parts_bp = Blueprint('parts', __name__)


@parts_bp.route('', methods=['GET'])
def list_parts():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        parts = Part.query.filter_by(user_id=user.id).order_by(Part.name).all()
        return jsonify([p.to_dict() for p in parts])

    return _inner()


@parts_bp.route('', methods=['POST'])
def create_part():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        data = request.get_json() or {}
        part = Part(
            user_id=user.id,
            name=data.get('name', ''),
            interval_km=float(data.get('interval_km', 0)),
            last_troca_km=float(data.get('last_troca_km', 0)),
            km_app_at_troca=float(data.get('km_app_at_troca', 0)),
            warn_pct=int(data.get('warn_pct', 20)),
            last_troca_date=data.get('last_troca_date', ''),
            note=data.get('note', ''),
        )
        db.session.add(part)
        db.session.commit()
        return jsonify(part.to_dict()), 201

    return _inner()


@parts_bp.route('/<int:part_id>', methods=['PUT'])
def update_part(part_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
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

    return _inner()


@parts_bp.route('/<int:part_id>', methods=['DELETE'])
def delete_part(part_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        part = Part.query.filter_by(id=part_id, user_id=user.id).first()
        if not part:
            return jsonify({'error': 'Peça não encontrada'}), 404
        db.session.delete(part)
        db.session.commit()
        return jsonify({'ok': True})

    return _inner()


@parts_bp.route('/<int:part_id>/troca', methods=['POST'])
def registrar_troca(part_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        part = Part.query.filter_by(id=part_id, user_id=user.id).first()
        if not part:
            return jsonify({'error': 'Peça não encontrada'}), 404
        data = request.get_json() or {}
        part.last_troca_km   = float(data.get('km', part.last_troca_km))
        part.km_app_at_troca = float(data.get('km_app_at_troca', part.km_app_at_troca))
        part.last_troca_date = data.get('date', part.last_troca_date)
        db.session.commit()
        return jsonify(part.to_dict())

    return _inner()
