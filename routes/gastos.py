from flask import Blueprint, request, jsonify
from models import db, Gasto
from auth import jwt_required, current_user

gastos_bp = Blueprint('gastos', __name__)


@gastos_bp.route('', methods=['GET'])
@jwt_required
def list_gastos():
    user = current_user()
    gastos = (
        Gasto.query
        .filter_by(user_id=user.id)
        .order_by(Gasto.date.desc(), Gasto.id.desc())
        .all()
    )
    return jsonify([g.to_dict() for g in gastos])


@gastos_bp.route('', methods=['POST'])
@jwt_required
def create_gasto():
    user = current_user()
    data = request.get_json() or {}
    gasto = Gasto(
        user_id=user.id,
        date=data.get('date', ''),
        valor=float(data.get('valor', 0)),
        litros=float(data.get('litros', 0)),
        km_odometro=float(data.get('km', 0)),
    )
    db.session.add(gasto)
    db.session.commit()
    return jsonify(gasto.to_dict()), 201


@gastos_bp.route('/<int:gasto_id>', methods=['PUT'])
@jwt_required
def update_gasto(gasto_id):
    user = current_user()
    gasto = Gasto.query.filter_by(id=gasto_id, user_id=user.id).first()
    if not gasto:
        return jsonify({'error': 'Gasto não encontrado'}), 404
    data = request.get_json() or {}
    if 'date'   in data: gasto.date        = data['date']
    if 'valor'  in data: gasto.valor        = float(data['valor'])
    if 'litros' in data: gasto.litros       = float(data['litros'])
    if 'km'     in data: gasto.km_odometro  = float(data['km'])
    db.session.commit()
    return jsonify(gasto.to_dict())


@gastos_bp.route('/<int:gasto_id>', methods=['DELETE'])
@jwt_required
def delete_gasto(gasto_id):
    user = current_user()
    gasto = Gasto.query.filter_by(id=gasto_id, user_id=user.id).first()
    if not gasto:
        return jsonify({'error': 'Gasto não encontrado'}), 404
    db.session.delete(gasto)
    db.session.commit()
    return jsonify({'ok': True})
