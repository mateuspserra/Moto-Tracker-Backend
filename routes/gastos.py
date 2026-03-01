"""
routes/gastos.py — API de abastecimentos de gasolina

GET    /api/gastos        → lista todos os abastecimentos
POST   /api/gastos        → registra novo abastecimento
DELETE /api/gastos/<id>   → remove abastecimento
"""

from flask import Blueprint, jsonify, request
from models import db, Gasto

gastos_bp = Blueprint('gastos', __name__)


@gastos_bp.route('', methods=['GET'])
def get_gastos():
    """Retorna todos os abastecimentos ordenados por data decrescente."""
    gastos = Gasto.query.order_by(Gasto.date.desc(), Gasto.km.desc()).all()
    return jsonify([g.to_dict() for g in gastos])


@gastos_bp.route('', methods=['POST'])
def add_gasto():
    """
    Registra novo abastecimento.
    Body JSON: { date, valor, litros?, km? }
    """
    data   = request.get_json()
    date   = data.get('date')
    valor  = float(data.get('valor', 0))
    litros = float(data.get('litros', 0))
    km     = float(data.get('km', 0))

    if not date or valor <= 0:
        return jsonify({'error': 'Dados inválidos'}), 400

    # Valida odômetro: não pode ser menor que o último registrado
    if km > 0:
        ultimo = Gasto.query.filter(Gasto.km > 0).order_by(Gasto.km.desc()).first()
        if ultimo and km < ultimo.km:
            return jsonify({
                'error': f'Odômetro não pode ser menor que o último registrado ({int(ultimo.km)} km)'
            }), 400

    gasto = Gasto(date=date, valor=valor, litros=litros, km=km)
    db.session.add(gasto)
    db.session.commit()
    return jsonify(gasto.to_dict()), 201


@gastos_bp.route('/<int:gasto_id>', methods=['DELETE'])
def delete_gasto(gasto_id):
    """Remove um abastecimento pelo ID."""
    gasto = Gasto.query.get_or_404(gasto_id)
    db.session.delete(gasto)
    db.session.commit()
    return jsonify({'ok': True})
