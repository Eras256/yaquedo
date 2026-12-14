"""POST /webhooks/shopify: HMAC X-Shopify-Hmac-Sha256, orders/create, orders/cancelled, app/uninstalled y cumplimiento."""

import json
import logging
import os

from yaquedo import cargos, datos, secretos, sincronizar
from yaquedo.firmas import verificar_shopify
from yaquedo.http import cuerpo_crudo, headers, respuesta

log = logging.getLogger()
log.setLevel(logging.INFO)


def shop_id(dominio: str) -> str:
    return dominio.removesuffix(".myshopify.com")


def es_nuestro_metodo(pedido: dict) -> bool:
    marca = os.environ.get("METODO_PAGO", "codi").lower()
    return any(marca in (g or "").lower() for g in pedido.get("payment_gateway_names") or [])


def orden_creada(shop: str, pedido: dict) -> str:
    if not es_nuestro_metodo(pedido):
        return "OTRO_METODO"
    if pedido.get("currency", "MXN") != "MXN":
        return "MONEDA_NO_MXN"
    if not pedido.get("confirmation_number"):
        log.warning("orders/create %s sin confirmation_number: la página de Gracias no podrá encontrar el cobro",
                    pedido.get("id"))
    cargo = cargos.crear(shop, str(pedido["id"]), pedido["order_number"], pedido["total_price"],
                         confirmacion=pedido.get("confirmation_number"))
    token = sincronizar.token_pedido(datos.obtener_cargo(cargo["chargeId"]))
    return f"CARGO {cargo['chargeId']} token {token}"


def handler(event, context):
    cuerpo = cuerpo_crudo(event)
    h = headers(event)
    secreto = secretos.shopify_api_secret()
    if not secreto or not verificar_shopify(cuerpo, h.get("x-shopify-hmac-sha256"), secreto):
        return respuesta(401, {"error": "hmac inválido"})

    tema = h.get("x-shopify-topic", "")
    shop = shop_id(h.get("x-shopify-shop-domain", ""))
    webhook_id = h.get("x-shopify-webhook-id") or h.get("x-shopify-event-id")
    if webhook_id and not datos.registrar_evento(f"shopify:{webhook_id}", "shopify", shop, tema):
        return respuesta(200, {"resultado": "REPETIDO"})

    payload = json.loads(cuerpo or b"{}")
    try:
        if tema == "orders/create":
            datos.asegurar_shop(shop, h["x-shopify-shop-domain"])
            resultado = orden_creada(shop, payload)
        elif tema == "orders/cancelled":
            cargo = datos.cargo_por_pedido(shop, str(payload.get("id", "")))
            if not cargo:
                resultado = "SIN_COBRO"
            else:
                resultado = "COBRO_CERRADO" if datos.marcar_cancelado(cargo["chargeId"]) else "YA_PAGADO_ANOTADO"
        elif tema == "app/uninstalled":
            registro = datos.obtener_shop(shop) or {"shopId": shop}
            datos.guardar_shop(registro | {"estado": "DESINSTALADA"})
            # El token ya no sirve; las llaves de pey son de la tienda y no las guardamos más tiempo del necesario.
            for ruta in ("shopify_token", "pey_api_key", "pey_webhook_secret"):
                secretos.borrar(f"shops/{shop}/{ruta}")
            resultado = "DESINSTALADA"
        elif tema == "shop/redact":
            datos.shops().delete_item(Key={"shopId": shop})
            resultado = "TIENDA_BORRADA"
        elif tema in ("customers/data_request", "customers/redact"):
            # No guardamos datos de clientes (ni el celular del push): no hay nada que entregar o borrar.
            resultado = "SIN_DATOS_DE_CLIENTE"
        else:
            resultado = "IGNORADO"
    except Exception:
        if webhook_id:
            datos.borrar_evento(f"shopify:{webhook_id}")
        log.exception("error en %s de %s", tema, shop)
        raise
    if webhook_id:
        datos.marcar_evento(f"shopify:{webhook_id}", resultado)
    log.info("shopify %s %s -> %s", tema, shop, resultado)
    return respuesta(200, {"resultado": resultado})
