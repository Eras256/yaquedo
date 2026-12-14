"""Cliente mínimo de la API de pey. Nunca llama a POST /bank-account."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .util import concepto as limpiar_concepto


class ErrorPey(Exception):
    def __init__(self, status: int, cuerpo: str):
        super().__init__(f"pey respondió {status}: {cuerpo[:300]}")
        self.status = status


def _base() -> str:
    return os.environ.get("PEY_BASE_URL", "https://api.pey.mx")


def _llamar(metodo: str, ruta: str, api_key: str, cuerpo: dict | None = None) -> dict:
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(
        _base() + ruta,
        data=datos,
        method=metodo,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "yaquedo/0.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            texto = r.read().decode()
    except urllib.error.HTTPError as e:
        raise ErrorPey(e.code, e.read().decode(errors="replace")) from e
    return json.loads(texto) if texto else {}


def _cuerpo_cobro(monto, concepto: str, num_ref: str, expiracion: int, metadata: dict) -> dict:
    if not (num_ref.isdigit() and 1 <= len(num_ref) <= 7):
        raise ValueError("numRef debe tener de 1 a 7 dígitos")
    return {
        "amount": float(monto),
        "concept": limpiar_concepto(concepto),
        "numRef": num_ref,
        "expiration": expiracion,
        "metadata": {k: str(v) for k, v in metadata.items()},
    }


def crear_qr(api_key: str, monto, concepto: str, num_ref: str, expiracion: int, metadata: dict) -> dict:
    """POST /codi/qr -> {id, qrString, qrImage?}. expiracion en segundos (mínimo 360)."""
    return _llamar("POST", "/codi/qr", api_key, _cuerpo_cobro(monto, concepto, num_ref, expiracion, metadata))


def crear_push(api_key: str, telefono: str, monto, concepto: str, num_ref: str, expiracion: int, metadata: dict) -> dict:
    """POST /codi/pn -> {transactionId, codiId}."""
    cuerpo = _cuerpo_cobro(monto, concepto, num_ref, expiracion, metadata) | {"phoneNumber": telefono}
    return _llamar("POST", "/codi/pn", api_key, cuerpo)


def transacciones(api_key: str, next_token: str | None = None) -> dict:
    """GET /transaction/api-key -> {items: [...], nextToken}. Hasta 80 por página, las más nuevas primero."""
    ruta = "/transaction/api-key" + (f"?nextToken={urllib.parse.quote(next_token)}" if next_token else "")
    return _llamar("GET", ruta, api_key)


def consultar_transaccion(api_key: str, transaction_id: str) -> dict:
    return _llamar("GET", f"/transaction/{urllib.parse.quote(transaction_id)}", api_key)


def consultar_qr(api_key: str, codi_qr_id: str) -> dict:
    """GET /transaction/codi/qr/{id} -> {items: [hasta 20 transacciones], nextToken}."""
    return _llamar("GET", f"/transaction/codi/qr/{urllib.parse.quote(codi_qr_id)}", api_key)
