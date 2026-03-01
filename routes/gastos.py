from flask import Blueprint, jsonify, request, session
from models import db, Gasto, User

gastos_bp = Blueprint('gastos', __name__)

def get_uid():
    return session.get('user_id')

def is_admin():
    u = User.query.get(get_uid())
    return u and u.is_admin

@gastos_bp.route('', methods=['GET'])
def get_gastos():
    uid = get_uid()
    target = request.args.get('user_id', type=int)
    if is_admin() and target:
        gastos = Gasto.query.filter_by(user_id=target).order_by(Gasto.date.desc(), Gasto.km.desc()).all()
    else:
        gastos = Gasto.query.filter_by(user_id=uid).order_by(Gasto.date.desc(), Gasto.km.desc()).all()
    return jsonify([g.to_dict() for g in gastos])

@gastos_bp.route('', methods=['POST'])
def add_gasto():
    uid    = get_uid()
    data   = request.get_json()
    date   = data.get('date')
    valor  = float(data.get('valor', 0))
    litros = float(data.get('litros', 0))
    km     = float(data.get('km', 0))
    if not date or valor <= 0:
        return jsonify({'error': 'Dados inválidos'}), 400
    if km > 0:
        ultimo = Gasto.query.filter_by(user_id=uid).filter(Gasto.km > 0).order_by(Gasto.km.desc()).first()
        if ultimo and km < ultimo.km:
            return jsonify({'error': f'Odômetro menor que o último ({int(ultimo.km)} km)'}), 400
    gasto = Gasto(user_id=uid, date=date, valor=valor, litros=litros, km=km)
    db.session.add(gasto)
    db.session.commit()
    return jsonify(gasto.to_dict()), 201

@gastos_bp.route('/<int:gasto_id>', methods=['DELETE'])
def delete_gasto(gasto_id):
    uid   = get_uid()
    gasto = Gasto.query.get_or_404(gasto_id)
    if gasto.user_id != uid and not is_admin():
        return jsonify({'error': 'Acesso negado'}), 403
    db.session.delete(gasto)
    db.session.commit()
    return jsonify({'ok': True})
