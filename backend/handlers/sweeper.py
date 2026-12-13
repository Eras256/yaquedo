"""EventBridge cada 5 min. Un cobro vencido o rechazado no manda evento: el barrido lo pasa a VENCIDO.
También reintenta marcar en Shopify los cargos pagados cuya sincronización falló."""

import logging
import time

from yaquedo import datos, sincronizar
from yaquedo.conciliacion import estado_por_barrido

log = logging.getLogger()
log.setLevel(logging.INFO)


def handler(event, context):
    ahora = int(time.time())
    vencidos = sum(
        1 for c in datos.cargos_pendientes()
        if estado_por_barrido(c, ahora) == "VENCIDO" and datos.marcar_vencido(c["chargeId"])
    )
    reintentos = [sincronizar.pagado(c) for c in datos.cargos_sin_sincronizar()]
    tokens = [sincronizar.token_pedido(c) for c in datos.cargos_sin_token()]
    log.info("barrido: %d vencidos, %d reintentos a Shopify (%s), %d tokens (%s)",
             vencidos, len(reintentos), reintentos, len(tokens), tokens)
    return {"vencidos": vencidos, "reintentos": len(reintentos), "tokens": len(tokens)}
