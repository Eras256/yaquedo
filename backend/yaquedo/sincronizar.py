"""Efectos en Shopify. Si Shopify falla, el cargo queda con shopifySync=PENDIENTE y el barrido reintenta."""

import logging

from . import datos, secretos, shopify
from .firmas import firmar_token

log = logging.getLogger()


def _tienda(shop: str) -> tuple[str, str] | None:
    registro = datos.obtener_shop(shop)
    token = secretos.shopify_token(shop)
    if not registro or not token or not registro.get("dominio"):
        return None
    return registro["dominio"], token


def pagado(cargo: dict) -> str:
    destino = _tienda(cargo["shop"])
    if not destino or not cargo.get("orderId"):
        datos.marcar_sync(cargo["chargeId"], "SIN_TIENDA")
        return "SIN_TIENDA"
    try:
        shopify.marcar_pagado(*destino, cargo["orderId"], cargo.get("trackingKey", ""))
    except Exception:
        log.exception("Shopify falló al marcar pagado el cargo %s", cargo["chargeId"])
        return "PENDIENTE"
    datos.marcar_sync(cargo["chargeId"], "OK")
    return "OK"


def token_pedido(cargo: dict) -> str:
    """Escribe el token firmado del cobro en el metafield del pedido, una sola vez."""
    if cargo.get("metafieldSync") == "OK":
        return "OK"
    destino = _tienda(cargo["shop"])
    if not destino or not cargo.get("orderId"):
        datos.marcar_campo(cargo["chargeId"], "metafieldSync", "SIN_TIENDA")
        return "SIN_TIENDA"
    try:
        shopify.guardar_token(*destino, cargo["orderId"], firmar_token(cargo["chargeId"], secretos.llave_tokens()))
    except Exception:
        log.exception("Shopify falló al guardar el token del cargo %s", cargo["chargeId"])
        datos.marcar_campo(cargo["chargeId"], "metafieldSync", "PENDIENTE")
        return "PENDIENTE"
    datos.marcar_campo(cargo["chargeId"], "metafieldSync", "OK")
    return "OK"


def duplicado(cargo: dict, pago) -> None:
    destino = _tienda(cargo["shop"])
    if destino and cargo.get("orderId"):
        try:
            shopify.marcar_duplicado(*destino, cargo["orderId"], pago.transaction_id, pago.tracking_key)
        except Exception:
            log.exception("Shopify falló al marcar duplicado el cargo %s", cargo["chargeId"])


def monto_distinto(cargo: dict, pago) -> None:
    destino = _tienda(cargo["shop"])
    if destino and cargo.get("orderId"):
        try:
            shopify.marcar_monto_distinto(*destino, cargo["orderId"], pago.monto, pago.tracking_key)
        except Exception:
            log.exception("Shopify falló al marcar monto distinto el cargo %s", cargo["chargeId"])
