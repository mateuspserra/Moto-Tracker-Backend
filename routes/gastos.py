from flask import Blueprint, request, jsonify, current_app
from models import db, Gasto

gastos_bp = Blueprint('gastos', __name__)


@gastos_bp.route('', methods=['GET'])
def list_gastos():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        limit = request.args.get('limit', type=int)
        page  = request.args.get('page',  type=int, default=1)

        q = (
            Gasto.query
            .filter_by(user_id=user.id)
            .order_by(Gasto.date.desc(), Gasto.id.desc())
        )

        if limit:
            offset = (page - 1) * limit
            total  = q.count()
            gastos = q.offset(offset).limit(limit).all()
            return jsonify({
                'data':  [g.to_dict() for g in gastos],
                'total': total,
                'page':  page,
                'limit': limit,
            })

        return jsonify([g.to_dict() for g in q.all()])

    return _inner()


@gastos_bp.route('', methods=['POST'])
def create_gasto():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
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

    return _inner()


@gastos_bp.route('/<int:gasto_id>', methods=['PUT'])
def update_gasto(gasto_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        gasto = Gasto.query.filter_by(id=gasto_id, user_id=user.id).first()
        if not gasto:
            return jsonify({'error': 'Gasto não encontrado'}), 404
        data = request.get_json() or {}
        if 'date'   in data: gasto.date         = data['date']
        if 'valor'  in data: gasto.valor         = float(data['valor'])
        if 'litros' in data: gasto.litros        = float(data['litros'])
        if 'km'     in data: gasto.km_odometro   = float(data['km'])
        db.session.commit()
        return jsonify(gasto.to_dict())

    return _inner()


@gastos_bp.route('/<int:gasto_id>', methods=['DELETE'])
def delete_gasto(gasto_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        gasto = Gasto.query.filter_by(id=gasto_id, user_id=user.id).first()
        if not gasto:
            return jsonify({'error': 'Gasto não encontrado'}), 404
        db.session.delete(gasto)
        db.session.commit()
        return jsonify({'ok': True})

    return _inner()
