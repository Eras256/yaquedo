"""POST /webhooks/pey/{shopId}: firma Standard Webhooks, deduplicación por webhook-id y conciliación por ids."""

import logging

from yaquedo import datos, pey, secretos, sincronizar
from yaquedo.conciliacion import EVENTOS_DE_PAGO, Resultado, centavos, conciliar, extraer_pago
from yaquedo.firmas import FirmaInvalida, verificar_pey
from yaquedo.http import cuerpo_crudo, headers, respuesta

log = logging.getLogger()
log.setLevel(logging.INFO)


def confirmar_en_pey(shop: str, pago) -> bool | None:
    """Antes de marcar pagado por un aviso, le preguntamos a pey por esa transacción.
    True: pey la tiene PAGADA por el mismo monto. False: pey dice otra cosa. None: no se pudo consultar."""
    api_key = secretos.pey_api_key(shop)
    if not api_key or not pago.transaction_id:
        return None
    try:
        tx = pey.consultar_transaccion(api_key, pago.transaction_id)
    except Exception:
        log.exception("no se pudo confirmar en pey la transacción %s", pago.transaction_id)
        return None
    base = (tx.get("amountBreakdown") or {}).get("base")
    monto = base if base is not None else tx.get("amount")
    return tx.get("status") == "PAID" and monto is not None and centavos(monto) == pago.monto


def procesar(shop: str, payload: dict, origen: str = "webhook") -> Resultado:
    """origen webhook: llegó un aviso firmado. consulta o barrido: el payload salió de una consulta a pey."""
    pago = extraer_pago(payload)
    if pago.tipo not in EVENTOS_DE_PAGO:
        return Resultado.IGNORADO
    cargo = datos.obtener_cargo(pago.charge_id) if pago.charge_id else None
    if cargo and cargo["shop"] != shop:
        cargo = None
    resultado = conciliar(cargo, pago)

    if resultado == Resultado.PAGADO:
        verificado = True if origen != "webhook" else confirmar_en_pey(shop, pago)
        if verificado is False:
            # El aviso trae firma válida pero pey no confirma el pago: no se marca. Si el pago es real,
            # la consulta de la página del cliente o el barrido lo encuentran en pey y lo marcan.
            log.warning("pey no confirmó la transacción %s del cobro %s", pago.transaction_id, cargo["chargeId"])
            return Resultado.NO_CONFIRMADO_EN_PEY
        if datos.marcar_pagado(cargo["chargeId"], pago, origen=origen, verificado=bool(verificado)):
            sincronizar.pagado(datos.obtener_cargo(cargo["chargeId"]))
            return resultado
        resultado = conciliar(datos.obtener_cargo(cargo["chargeId"]), pago)

    if resultado == Resultado.DUPLICADO:
        if datos.agregar_a_conjunto(cargo["chargeId"], "pagosDuplicados", pago.transaction_id or "sin-id"):
            sincronizar.duplicado(cargo, pago)
        else:
            resultado = Resultado.YA_PROCESADO
    elif resultado == Resultado.PEDIDO_CANCELADO:
        if datos.agregar_a_conjunto(cargo["chargeId"], "pagosPedidoCancelado", pago.transaction_id or "sin-id"):
            sincronizar.pedido_cancelado(cargo, pago)
        else:
            resultado = Resultado.YA_PROCESADO
    elif resultado == Resultado.MONTO_DISTINTO:
        if datos.marcar_monto_distinto(cargo["chargeId"], pago.transaction_id or "sin-id"):
            sincronizar.monto_distinto(cargo, pago)
        else:
            resultado = Resultado.YA_PROCESADO
    return resultado


def handler(event, context):
    shop = (event.get("pathParameters") or {}).get("shopId", "")
    secreto = secretos.pey_webhook_secret(shop) if shop else None
    if not secreto:
        return respuesta(404, {"error": "tienda desconocida"})

    cuerpo = cuerpo_crudo(event)
    h = headers(event)
    try:
        payload = verificar_pey(cuerpo, h, secreto)
    except FirmaInvalida as e:
        log.warning("firma inválida para %s: %s", shop, e)
        return respuesta(401, {"error": "firma inválida"})

    webhook_id = h["webhook-id"]
    if not datos.registrar_evento(webhook_id, "pey", shop, cuerpo.decode(errors="replace")):
        return respuesta(200, {"resultado": "REPETIDO"})

    try:
        resultado = procesar(shop, payload)
    except Exception:
        datos.borrar_evento(webhook_id)
        log.exception("error procesando %s", webhook_id)
        raise
    datos.marcar_evento(webhook_id, resultado.value)
    log.info("webhook %s tienda %s tipo %s -> %s", webhook_id, shop, payload.get("type"), resultado.value)
    return respuesta(200, {"resultado": resultado.value})
