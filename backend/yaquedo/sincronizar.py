"""Efectos en Shopify. Si Shopify falla, el cargo queda con shopifySync=PENDIENTE y el barrido reintenta."""

import logging

from . import datos, secretos, shopify, token_shopify
from .firmas import firmar_token

log = logging.getLogger()


def _tienda(shop: str) -> tuple[str, str] | None:
    registro = datos.obtener_shop(shop)
    if not registro or not registro.get("dominio"):
        return None
    token = token_shopify.vigente(shop, registro["dominio"])
    if not token:
        return None
    return registro["dominio"], token


def _en_shopify(shop: str, destino: tuple[str, str], accion, *args) -> None:
    """Si Shopify rechaza el token (venció o lo revocaron), se renueva una vez y se reintenta."""
    try:
        accion(*destino, *args)
    except shopify.TokenRechazado:
        nuevo = token_shopify.renovar(shop, destino[0])
        if not nuevo:
            raise
        accion(destino[0], nuevo, *args)


def crear_pedido(shop: str, concepto: str, monto: str) -> tuple[str, int]:
    destino = _tienda(shop)
    if not destino:
        raise RuntimeError("la tienda no tiene permiso de Shopify vigente")
    try:
        return shopify.crear_pedido(*destino, concepto, monto)
    except shopify.TokenRechazado:
        nuevo = token_shopify.renovar(shop, destino[0])
        if not nuevo:
            raise
        return shopify.crear_pedido(destino[0], nuevo, concepto, monto)


def pagado(cargo: dict) -> str:
    destino = _tienda(cargo["shop"])
    if not destino or not cargo.get("orderId"):
        datos.marcar_sync(cargo["chargeId"], "SIN_TIENDA")
        return "SIN_TIENDA"
    try:
        _en_shopify(cargo["shop"], destino, shopify.marcar_pagado, cargo["orderId"], cargo.get("trackingKey", ""))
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
        _en_shopify(cargo["shop"], destino, shopify.guardar_token, cargo["orderId"],
                    firmar_token(cargo["chargeId"], secretos.llave_tokens()))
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
            _en_shopify(cargo["shop"], destino, shopify.marcar_duplicado, cargo["orderId"], pago.transaction_id,
                        pago.tracking_key)
        except Exception:
            log.exception("Shopify falló al marcar duplicado el cargo %s", cargo["chargeId"])


def sin_pago(cargo: dict, horas: int, cancelar: bool) -> bool:
    destino = _tienda(cargo["shop"])
    if not destino or not cargo.get("orderId"):
        return False
    try:
        _en_shopify(cargo["shop"], destino, shopify.marcar_sin_pago, cargo["orderId"], horas)
        if cancelar:
            _en_shopify(cargo["shop"], destino, shopify.cancelar_sin_pago, cargo["orderId"], horas)
    except Exception:
        log.exception("Shopify falló con el pedido sin pago del cargo %s", cargo["chargeId"])
        return False
    return True


def pedido_cancelado(cargo: dict, pago) -> None:
    destino = _tienda(cargo["shop"])
    if destino and cargo.get("orderId"):
        try:
            _en_shopify(cargo["shop"], destino, shopify.marcar_pago_cancelado, cargo["orderId"], pago.monto,
                        pago.tracking_key)
        except Exception:
            log.exception("Shopify falló al anotar el pago al pedido cancelado %s", cargo["chargeId"])


def monto_distinto(cargo: dict, pago) -> None:
    destino = _tienda(cargo["shop"])
    if destino and cargo.get("orderId"):
        try:
            _en_shopify(cargo["shop"], destino, shopify.marcar_monto_distinto, cargo["orderId"], pago.monto,
                        pago.tracking_key)
        except Exception:
            log.exception("Shopify falló al marcar monto distinto el cargo %s", cargo["chargeId"])
