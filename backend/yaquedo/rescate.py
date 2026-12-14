"""Pagos cuyo webhook nunca llegó. El barrido le pregunta a pey (GET /transaction/api-key) por los
pagos de la tienda y, si alguno es de un cobro que aquí sigue abierto, lo procesa igual que un webhook.
Si el webhook llega después, la conciliación lo ve como YA_PROCESADO por su transactionId."""

import logging
import time

from . import pey
from .conciliacion import _external_metadata

log = logging.getLogger()

PAGINAS = 2
VENTANA = 48 * 3600
TIPO = {"API_CODI_QR": "codi.qr.payment_received", "API_CODI_PN": "codi.pn.payment_received"}


def abiertos(cargos: list[dict], ahora: int | None = None) -> dict[str, dict]:
    """Cobros que pudieron pagarse sin que nos enteráramos: pendientes, vencidos o cancelados de las últimas 48 h."""
    ahora = ahora or int(time.time())
    return {
        c["chargeId"]: c for c in cargos
        if c["status"] in ("PENDIENTE", "VENCIDO", "CANCELADO") and int(c.get("creado", 0)) >= ahora - VENTANA
    }


def como_webhook(tx: dict) -> dict | None:
    """Convierte una transacción PAID de pey al mismo payload que manda su webhook."""
    tipo = TIPO.get(tx.get("payableType"))
    if tx.get("status") != "PAID" or not tipo:
        return None
    base = (tx.get("amountBreakdown") or {}).get("base")
    return {"type": tipo, "data": {
        "amount": base if base is not None else tx.get("amount", 0),
        "codiQrId": tx.get("payableId") if tipo == "codi.qr.payment_received" else None,
        "transactionId": tx.get("id"),
        "datePaid": str(tx.get("datePaid") or ""),
        "metadata": tx.get("metadata") or {},
    }}


def de_qr(tx: dict, codi_qr_id: str) -> dict | None:
    """GET /transaction/codi/qr/{id} no trae payableType ni payableId: el QR es el que consultamos."""
    return como_webhook(tx | {"payableType": "API_CODI_QR", "payableId": codi_qr_id})


def del_cobro(cargo: dict, api_key: str) -> list[dict]:
    """Pagos en pey de los QR y cobros al celular de este cargo."""
    payloads = []
    for qr in sorted(cargo.get("codiQrIds") or set()):
        for tx in pey.consultar_qr(api_key, qr).get("items") or []:
            p = de_qr(tx, qr)
            if p:
                payloads.append(p)
    for tid in sorted(cargo.get("pushIds") or set()):
        p = como_webhook(pey.consultar_transaccion(api_key, tid))
        if p:
            payloads.append(p)
    return payloads


def pagos_perdidos(shop: str, api_key: str, ids_abiertos: set[str]) -> list[dict]:
    """Payloads de pagos en pey cuyo chargeId sigue abierto aquí."""
    encontrados, siguiente = [], None
    for _ in range(PAGINAS):
        pagina = pey.transacciones(api_key, siguiente)
        for tx in pagina.get("items") or []:
            ext = _external_metadata((tx.get("metadata") or {}))
            if ext.get("shop") == shop and ext.get("chargeId") in ids_abiertos:
                payload = como_webhook(tx)
                if payload:
                    encontrados.append(payload)
        siguiente = pagina.get("nextToken")
        if not siguiente:
            break
    return encontrados
