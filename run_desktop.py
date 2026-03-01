"""
run_desktop.py — Abre o app como janela desktop usando pywebview

Instale: pip install pywebview
Use:     python run_desktop.py

Funciona em Windows, macOS e Linux.
O servidor Flask roda em background na porta 5000.
"""

import threading
import time
import webview
from app import app


def start_flask():
    """Inicia o servidor Flask em thread separada."""
    app.run(port=5000, debug=False, use_reloader=False)


if __name__ == '__main__':
    # Inicia Flask em background
    flask_thread = threading.Thread(target=start_flask, daemon=True)
    flask_thread.start()

    # Aguarda o servidor subir
    time.sleep(1.2)

    # Abre a janela do app
    webview.create_window(
        title='99 Moto Tracker',
        url='http://localhost:5000',
        width=480,
        height=820,
        resizable=True,
    )
    webview.start()
