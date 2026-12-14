"""Lo que ve la tienda en el bloque del pedido, en el admin de Shopify.

Los datos para devolver un pago doble (monto, banco, últimos 4 de la CLABE, clave de rastreo)
se leen de pey en cada consulta y no se guardan en nuestra base."""

import logging

from yaquedo import datos, pey, secretos
from yaquedo.firmas import firmar_token

log = logging.getLogger()

# Código SPEI de Banxico (bankCode de pey, p. ej. 40002) -> nombre corto.
BANCOS = {
    "002": "Banamex", "012": "BBVA", "014": "Santander", "021": "HSBC", "030": "Bajío",
    "036": "Inbursa", "044": "Scotiabank", "058": "Banregio", "072": "Banorte", "127": "Azteca",
    "130": "Compartamos", "137": "BanCoppel", "638": "Nu", "646": "STP", "699": "Fondeadora",
    "722": "Mercado Pago", "728": "Spin by OXXO",
}


def _banco(codigo) -> str:
    c = str(codigo or "")
    return BANCOS.get(c[-3:], f"Banco {c}" if c else "Banco no informado")


def _pago(api_key: str, transaction_id: str) -> dict:
    """Un pago de pey, solo con lo que la tienda necesita para identificarlo o devolverlo."""
    if not transaction_id or transaction_id == "sin-id":
        return {"disponible": False}
    try:
        tx = pey.consultar_transaccion(api_key, transaction_id)
    except Exception:
        log.exception("no se pudo leer en pey la transacción de un pago")
        return {"disponible": False}
    m = tx.get("metadata") or {}
    clabe = str(m.get("clabe") or "")
    return {
        "disponible": True,
        "monto": (tx.get("amountBreakdown") or {}).get("base", tx.get("amount")),
        "fecha": tx.get("datePaid"),
        "banco": _banco(m.get("bankCode")),
        "cuenta": f"•••• {clabe[-4:]}" if len(clabe) >= 4 else None,
        "claveRastreo": m.get("trackingKey"),
    }


def vista(cargo: dict, api_url: str) -> dict:
    api_key = secretos.pey_api_key(cargo["shop"])
    dobles = sorted(cargo.get("pagosDuplicados") or ())
    distintos = sorted(cargo.get("pagosMontoDistinto") or ())
    token = firmar_token(cargo["chargeId"], secretos.llave_tokens())
    return {
        "estado": cargo["status"],
        "monto": str(cargo["amount"]),
        "pedido": cargo.get("numeroPedido"),
        "pagadoEl": cargo.get("datePaid"),
        "claveRastreo": cargo.get("trackingKey"),
        "qrGenerados": len(cargo.get("codiQrIds") or ()),
        "cobrosAlCelular": len(cargo.get("pushIds") or ()),
        "pagosDobles": [_pago(api_key, t) for t in dobles] if api_key else [],
        "pagosMontoDistinto": [_pago(api_key, t) for t in distintos] if api_key else [],
        "linkDePago": f"{api_url}/pagar/{token}" if cargo["status"] != "PAGADO" else None,
    }
