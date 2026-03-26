from flask import Blueprint, request, jsonify
from datetime import date as date_type
from models import db, Gasto
from auth import jwt_required, current_user
from schemas import safe_float, parse_date

gastos_bp = Blueprint('gastos', __name__)


@gastos_bp.route('', methods=['GET'])
@jwt_required
def list_gastos():
    user  = current_user()
    limit = request.args.get('limit', type=int)
    page  = request.args.get('page',  type=int, default=1)

    q = (
        Gasto.query
        .filter_by(user_id=user.id)
        .order_by(Gasto.date.desc(), Gasto.id.desc())
    )

    if limit:
        offset  = (page - 1) * limit
        total   = q.count()
        gastos  = q.offset(offset).limit(limit).all()
        return jsonify({
            'data':  [g.to_dict() for g in gastos],
            'total': total,
            'page':  page,
            'limit': limit,
        })

    return jsonify([g.to_dict() for g in q.all()])


@gastos_bp.route('', methods=['POST'])
@jwt_required
def create_gasto():
    user = current_user()
    data = request.get_json() or {}

    try:
        date_str = parse_date(data.get('date', ''), required=True, label='date')
        valor    = safe_float(data.get('valor',  0), label='valor')
        litros   = safe_float(data.get('litros', 0), label='litros')
        km       = safe_float(data.get('km',     0), label='km')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    gasto = Gasto(
        user_id     = user.id,
        date        = date_type.fromisoformat(date_str),
        valor       = valor,
        litros      = litros,
        km_odometro = km,
    )
    db.session.add(gasto)
    db.session.commit()
    return jsonify(gasto.to_dict()), 201


@gastos_bp.route('/<int:gasto_id>', methods=['PUT'])
@jwt_required
def update_gasto(gasto_id):
    user  = current_user()
    gasto = Gasto.query.filter_by(id=gasto_id, user_id=user.id).first()
    if not gasto:
        return jsonify({'error': 'Gasto não encontrado'}), 404

    data = request.get_json() or {}

    try:
        if 'date'   in data:
            gasto.date        = date_type.fromisoformat(
                parse_date(data['date'], required=True, label='date')
            )
        if 'valor'  in data:
            gasto.valor       = safe_float(data['valor'],  label='valor')
        if 'litros' in data:
            gasto.litros      = safe_float(data['litros'], label='litros')
        if 'km'     in data:
            gasto.km_odometro = safe_float(data['km'],     label='km')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    db.session.commit()
    return jsonify(gasto.to_dict())


@gastos_bp.route('/<int:gasto_id>', methods=['DELETE'])
@jwt_required
def delete_gasto(gasto_id):
    user  = current_user()
    gasto = Gasto.query.filter_by(id=gasto_id, user_id=user.id).first()
    if not gasto:
        return jsonify({'error': 'Gasto não encontrado'}), 404
    db.session.delete(gasto)
    db.session.commit()
    return jsonify({'ok': True})
