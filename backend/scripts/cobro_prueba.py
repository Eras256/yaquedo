"""Hito 1: crea un cobro CoDi real de $0.01 sin Shopify y muestra la URL de la página de pago.

Uso (con aws configure hecho y el stack desplegado):
  cd backend && .venv/bin/python scripts/cobro_prueba.py --shop demo --api https://xxxx.execute-api.mx-central-1.amazonaws.com
"""

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("TABLA_SHOPS", "yaquedo-shops")
os.environ.setdefault("TABLA_CHARGES", "yaquedo-charges")
os.environ.setdefault("TABLA_EVENTOS", "yaquedo-webhook-events")
os.environ.setdefault("AWS_DEFAULT_REGION", "mx-central-1")

from yaquedo import cargos, secretos  # noqa: E402
from yaquedo.firmas import firmar_token  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--shop", default="demo")
    p.add_argument("--api", required=True, help="ApiUrl que imprime cdk deploy")
    p.add_argument("--monto", default="0.01")
    a = p.parse_args()

    numero = int(time.time()) % 10_000_000
    cargo = cargos.crear(a.shop, f"prueba-{numero}", numero, a.monto)
    token = firmar_token(cargo["chargeId"], secretos.llave_tokens())
    print(f"Cargo {cargo['chargeId']}  numRef {cargo['numRef']}  concepto '{cargo['concept']}'  ${cargo['amount']}")
    print(f"Página de pago (ábrela en la PC y escanea con tu celular):\n  {a.api.rstrip('/')}/pagar/{token}")


if __name__ == "__main__":
    main()
