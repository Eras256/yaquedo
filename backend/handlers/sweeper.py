"""EventBridge cada 5 min.
1. Renueva el token de admin de Shopify de cada tienda antes de que venza (dura 24 h).
2. Le pregunta a pey por pagos cuyo webhook no llegó y los procesa igual que un webhook.
3. Un cobro vencido no manda evento: lo pasa a VENCIDO por la hora.
4. Reintenta en Shopify lo que falló (marcar pagado y el token del pedido)."""

import logging
import os
import time

from handlers.pey_webhook import procesar
from yaquedo import datos, rescate, secretos, sincronizar, token_shopify
from yaquedo.conciliacion import estado_por_barrido

log = logging.getLogger()
log.setLevel(logging.INFO)


def _renovar_tokens(ahora: int) -> int:
    renovados = 0
    for tienda in datos.tiendas():
        if tienda.get("dominio") and tienda.get("estado") != "DESINSTALADA":
            antes = token_shopify.leer(tienda["shopId"])
            if token_shopify.vigente(tienda["shopId"], tienda["dominio"], ahora) != antes[0]:
                renovados += 1
    return renovados


def _rescatar(ahora: int) -> list[str]:
    por_tienda: dict[str, set[str]] = {}
    for cid, c in rescate.abiertos(datos.cargos_pendientes() + datos.cargos_vencidos() + datos.cargos_cancelados(), ahora).items():
        por_tienda.setdefault(c["shop"], set()).add(cid)
    resultados = []
    for shop, ids in por_tienda.items():
        api_key = secretos.pey_api_key(shop)
        if not api_key:
            continue
        try:
            payloads = rescate.pagos_perdidos(shop, api_key, ids)
        except Exception:
            log.exception("no se pudo consultar a pey por pagos de %s", shop)
            continue
        for payload in payloads:
            r = procesar(shop, payload, origen="barrido")
            log.info("rescate tienda %s transacción %s -> %s", shop, payload["data"]["transactionId"], r.value)
            resultados.append(r.value)
    return resultados


def _sin_pago(ahora: int) -> list[str]:
    """Pedidos que pasaron el plazo sin pagar: etiqueta y nota; cancelar solo si la tienda lo prendió.
    Va después del rescate, así que un pago perdido se encuentra antes de llamar "sin pago" al pedido."""
    horas = int(os.environ.get("PLAZO_PAGO_HORAS", "48"))
    cancelar = os.environ.get("CANCELAR_SIN_PAGO", "false").lower() == "true"
    hechos = []
    for c in datos.cargos_pendientes() + datos.cargos_vencidos():
        if int(c.get("creado", 0)) + horas * 3600 > ahora or not datos.marcar_sin_pago(c["chargeId"], ahora):
            continue
        if sincronizar.sin_pago(c, horas, cancelar):
            hechos.append(c["chargeId"])
        else:
            datos.desmarcar_sin_pago(c["chargeId"])
    return hechos


def handler(event, context):
    ahora = int(time.time())
    tokens_shopify = _renovar_tokens(ahora)
    rescatados = _rescatar(ahora)
    vencidos = sum(
        1 for c in datos.cargos_pendientes()
        if estado_por_barrido(c, ahora) == "VENCIDO" and datos.marcar_vencido(c["chargeId"])
    )
    reintentos = [sincronizar.pagado(c) for c in datos.cargos_sin_sincronizar()]
    tokens = [sincronizar.token_pedido(c) for c in datos.cargos_sin_token()]
    sin_pago = _sin_pago(ahora)
    log.info("barrido: %d tokens de Shopify renovados, rescate %s, %d vencidos, %d reintentos a Shopify (%s), "
             "%d tokens (%s)", tokens_shopify, rescatados, vencidos, len(reintentos), reintentos, len(tokens), tokens)
    return {"vencidos": vencidos, "reintentos": len(reintentos), "tokens": len(tokens),
            "rescatados": len(rescatados), "tokensShopify": tokens_shopify, "sinPago": len(sin_pago)}
