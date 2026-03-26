from flask import Blueprint, request, jsonify
from models import db, Part, MaintenanceLog
from auth import jwt_required, current_user
from datetime import date as date_type
from schemas import safe_float, safe_int, parse_date

parts_bp = Blueprint('parts', __name__)


@parts_bp.route('', methods=['GET'])
@jwt_required
def list_parts():
    user   = current_user()
    limit  = request.args.get('limit', type=int)
    page   = request.args.get('page',  type=int, default=1)

    q = Part.query.filter_by(user_id=user.id).order_by(Part.id.asc())

    if limit:
        offset = (page - 1) * limit
        total  = q.count()
        parts  = q.offset(offset).limit(limit).all()
        return jsonify({
            'data':  [p.to_dict() for p in parts],
            'total': total,
            'page':  page,
            'limit': limit,
        })

    return jsonify([p.to_dict() for p in q.all()])


@parts_bp.route('', methods=['POST'])
@jwt_required
def create_part():
    user = current_user()
    data = request.get_json() or {}
    try:
        name            = str(data.get('name', '')).strip()
        if not name:
            return jsonify({'error': 'Campo "name" é obrigatório'}), 400
        interval_km     = safe_float(data.get('interval_km',     0), label='interval_km')
        last_troca_km   = safe_float(data.get('last_troca_km',   0), label='last_troca_km')
        km_app_at_troca = safe_float(data.get('km_app_at_troca', 0), label='km_app_at_troca')
        warn_pct        = safe_int(data.get('warn_pct', 20),          label='warn_pct')
        last_troca_date = parse_date(data.get('last_troca_date', ''), label='last_troca_date')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    part = Part(
        user_id         = user.id,
        name            = name,
        interval_km     = interval_km,
        last_troca_km   = last_troca_km,
        km_app_at_troca = km_app_at_troca,
        warn_pct        = warn_pct,
        last_troca_date = date_type.fromisoformat(last_troca_date) if last_troca_date else None,
        note            = str(data.get('note', '')),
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
    try:
        if 'name' in data:
            name = str(data['name']).strip()
            if not name:
                return jsonify({'error': 'Campo "name" não pode ser vazio'}), 400
            part.name = name
        if 'interval_km'     in data: part.interval_km     = safe_float(data['interval_km'],     label='interval_km')
        if 'last_troca_km'   in data: part.last_troca_km   = safe_float(data['last_troca_km'],   label='last_troca_km')
        if 'km_app_at_troca' in data: part.km_app_at_troca = safe_float(data['km_app_at_troca'], label='km_app_at_troca')
        if 'warn_pct'        in data: part.warn_pct        = safe_int(data['warn_pct'],           label='warn_pct')
        if 'last_troca_date' in data:
            d = parse_date(data['last_troca_date'], label='last_troca_date')
            part.last_troca_date = date_type.fromisoformat(d) if d else None
        if 'note'            in data: part.note            = str(data['note'])
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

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

    data = request.get_json() or {}
    try:
        km_odometro     = safe_float(data.get('km',              0), label='km')
        km_app_at_troca = safe_float(data.get('km_app_at_troca', 0), label='km_app_at_troca')
        custo           = safe_float(data.get('custo',           0), label='custo')
        raw_date        = parse_date(
            data.get('date', str(date_type.today())),
            required=True,
            label='date',
        )
        troca_date = date_type.fromisoformat(raw_date)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    note      = str(data.get('note', ''))
    km_rodado = max(0.0, km_app_at_troca - (part.km_app_at_troca or 0.0))

    log = MaintenanceLog(
        user_id     = user.id,
        part_id     = part.id,
        part_name   = part.name,
        km_odometro = km_odometro,
        km_rodado   = km_rodado,
        custo       = custo,
        note        = note,
        date        = troca_date,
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
