#!/bin/bash
set -e

# Define variável para compatibilidade com Python 3.14
export PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1

# Instala dependências sem isolamento de build para passar a variável de ambiente
pip install --no-build-isolation -r requirements.txt

echo "Build concluído com sucesso!"
