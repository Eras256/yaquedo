"""DynamoDB: tablas shops, charges y webhook_events. Las escrituras de estado son condicionales
para que un pedido nunca se marque dos veces aunque lleguen dos webhooks al mismo tiempo."""

import os
import time

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

TTL_EVENTOS = 30 * 24 * 3600


def _tabla(var: str):
    return boto3.resource("dynamodb").Table(os.environ[var])


def charges():
    return _tabla("TABLA_CHARGES")


def eventos():
    return _tabla("TABLA_EVENTOS")


def shops():
    return _tabla("TABLA_SHOPS")


def _condicional(fn) -> bool:
    try:
        fn()
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


# webhook_events -------------------------------------------------------------

def registrar_evento(webhook_id: str, origen: str, shop: str, cuerpo: str) -> bool:
    """True si es nuevo; False si ese webhook-id ya se recibió."""
    ahora = int(time.time())
    return _condicional(lambda: eventos().put_item(
        Item={
            "webhookId": webhook_id,
            "origen": origen,
            "shop": shop,
            "cuerpo": cuerpo,
            "recibido": ahora,
            "resultado": "PROCESANDO",
            "ttl": ahora + TTL_EVENTOS,
        },
        ConditionExpression="attribute_not_exists(webhookId)",
    ))


def marcar_evento(webhook_id: str, resultado: str) -> None:
    eventos().update_item(
        Key={"webhookId": webhook_id},
        UpdateExpression="SET resultado = :r",
        ExpressionAttributeValues={":r": resultado},
    )


def borrar_evento(webhook_id: str) -> None:
    eventos().delete_item(Key={"webhookId": webhook_id})


# shops ----------------------------------------------------------------------

def obtener_shop(shop: str) -> dict | None:
    return shops().get_item(Key={"shopId": shop}).get("Item")


def asegurar_shop(shop: str, dominio: str) -> None:
    """Alta automática con el primer webhook verificado; no pisa lo que ya tenga la tienda."""
    shops().update_item(
        Key={"shopId": shop},
        UpdateExpression="SET dominio = :d, estado = :a, alta = if_not_exists(alta, :t)",
        ExpressionAttributeValues={":d": dominio, ":a": "ACTIVA", ":t": int(time.time())},
    )


def guardar_shop(item: dict) -> None:
    shops().put_item(Item=item)


# charges --------------------------------------------------------------------

def obtener_cargo(charge_id: str) -> dict | None:
    return charges().get_item(Key={"chargeId": charge_id}, ConsistentRead=True).get("Item")


def cargo_por_pedido(shop: str, order_id: str) -> dict | None:
    r = charges().query(IndexName="porPedido", KeyConditionExpression=Key("shopOrder").eq(f"{shop}#{order_id}"))
    items = r.get("Items", [])
    return items[0] if items else None


def crear_cargo(item: dict) -> bool:
    return _condicional(lambda: charges().put_item(Item=item, ConditionExpression="attribute_not_exists(chargeId)"))


def cargos_pendientes() -> list[dict]:
    r = charges().query(IndexName="porEstado", KeyConditionExpression=Key("status").eq("PENDIENTE"))
    return r.get("Items", [])


def cargos_vencidos() -> list[dict]:
    r = charges().query(IndexName="porEstado", KeyConditionExpression=Key("status").eq("VENCIDO"))
    return r.get("Items", [])


def cargos_cancelados() -> list[dict]:
    r = charges().query(IndexName="porEstado", KeyConditionExpression=Key("status").eq("CANCELADO"))
    return r.get("Items", [])


def cargos_de_tienda(shop: str) -> list[dict]:
    """Para el CSV de contabilidad. Scan con filtro: la tabla es chica y es una descarga a mano."""
    items, kwargs = [], {"FilterExpression": Attr("shop").eq(shop)}
    while True:
        r = charges().scan(**kwargs)
        items += r.get("Items", [])
        if "LastEvaluatedKey" not in r:
            return items
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def marcar_cancelado(charge_id: str) -> bool:
    """El pedido se canceló en Shopify. Si no estaba pagado, el cobro se cierra (no más QR ni push);
    si ya estaba pagado, se queda PAGADO y solo se anota, porque la devolución es del flujo de Shopify."""
    cerrado = _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET #s = :c, pedidoCancelado = :si",
        ConditionExpression="#s IN (:p, :v, :md)",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":c": "CANCELADO", ":si": True, ":p": "PENDIENTE", ":v": "VENCIDO",
                                   ":md": "MONTO_DISTINTO"},
    ))
    if not cerrado:
        charges().update_item(Key={"chargeId": charge_id}, UpdateExpression="SET pedidoCancelado = :si",
                              ExpressionAttributeValues={":si": True})
    return cerrado


def marcar_sin_pago(charge_id: str, ahora: int) -> bool:
    """Una sola vez por cobro, y solo si sigue sin pagar."""
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET sinPago = :a",
        ConditionExpression="#s IN (:p, :v) AND attribute_not_exists(sinPago)",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":a": ahora, ":p": "PENDIENTE", ":v": "VENCIDO"},
    ))


def desmarcar_sin_pago(charge_id: str) -> None:
    """Si Shopify falló, el siguiente barrido lo vuelve a intentar."""
    charges().update_item(Key={"chargeId": charge_id}, UpdateExpression="REMOVE sinPago")


def todos_los_cargos() -> list[dict]:
    """Para la página pública de estado. Scan: la tabla es chica y la página se cachea 30 s."""
    items, kwargs = [], {}
    while True:
        r = charges().scan(**kwargs)
        items += r.get("Items", [])
        if "LastEvaluatedKey" not in r:
            return items
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def tiendas() -> list[dict]:
    return shops().scan().get("Items", [])


VENTANA_SIN_TIENDA = 7 * 24 * 3600


def _por_reintentar(cargo: dict, campo: str) -> bool:
    """PENDIENTE siempre; SIN_TIENDA (falta registro o token de la tienda) solo la primera semana."""
    estado = cargo.get(campo)
    if estado == "PENDIENTE":
        return True
    return estado == "SIN_TIENDA" and int(cargo.get("creado", 0)) >= int(time.time()) - VENTANA_SIN_TIENDA


def cargos_sin_sincronizar() -> list[dict]:
    r = charges().query(IndexName="porEstado", KeyConditionExpression=Key("status").eq("PAGADO"))
    return [c for c in r.get("Items", []) if _por_reintentar(c, "shopifySync")]


def marcar_pagado(charge_id: str, pago, origen: str = "webhook", verificado: bool = False,
                  ahora: int | None = None) -> bool:
    """Solo una escritura gana: la condición impide pasar a PAGADO dos veces.
    origen: webhook (aviso firmado de pey), consulta (la página del cliente le preguntó a pey) o barrido.
    verificado: pey confirmó el pago en una consulta propia, aparte del aviso."""
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression=(
            "SET #s = :pagado, transactionId = :t, trackingKey = :k, datePaid = :d, "
            "montoPagado = :m, shopifySync = :sync, origen = :o, verificadoEnPey = :ver, registradoEn = :r"
        ),
        ConditionExpression="#s IN (:p, :v, :md)",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":pagado": "PAGADO", ":p": "PENDIENTE", ":v": "VENCIDO", ":md": "MONTO_DISTINTO",
            ":t": pago.transaction_id or "", ":k": pago.tracking_key or "", ":d": pago.date_paid or "",
            ":m": pago.monto, ":sync": "PENDIENTE", ":o": origen, ":ver": bool(verificado),
            ":r": int(ahora or time.time()),
        },
    ))


def agregar_a_conjunto(charge_id: str, campo: str, transaction_id: str) -> bool:
    """Agrega el pago al conjunto; False si ya estaba (reintento)."""
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression=f"ADD {campo} :t",
        ConditionExpression=f"attribute_not_exists({campo}) OR NOT contains({campo}, :tx)",
        ExpressionAttributeValues={":t": {transaction_id}, ":tx": transaction_id},
    ))


def marcar_monto_distinto(charge_id: str, transaction_id: str) -> bool:
    nuevo = agregar_a_conjunto(charge_id, "pagosMontoDistinto", transaction_id)
    if nuevo:
        _condicional(lambda: charges().update_item(
            Key={"chargeId": charge_id},
            UpdateExpression="SET #s = :md",
            ConditionExpression="#s IN (:p, :v)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":md": "MONTO_DISTINTO", ":p": "PENDIENTE", ":v": "VENCIDO"},
        ))
    return nuevo


def marcar_vencido(charge_id: str) -> bool:
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET #s = :v",
        ConditionExpression="#s = :p",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":v": "VENCIDO", ":p": "PENDIENTE"},
    ))


def marcar_campo(charge_id: str, campo: str, valor: str) -> None:
    charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET #c = :v",
        ExpressionAttributeNames={"#c": campo},
        ExpressionAttributeValues={":v": valor},
    )


def marcar_sync(charge_id: str, estado: str) -> None:
    marcar_campo(charge_id, "shopifySync", estado)


def cargos_sin_token() -> list[dict]:
    """Cargos cuyo token no llegó al metafield; incluye vencidos para que la extensión pueda renovar el QR."""
    return [
        c
        for estado in ("PENDIENTE", "VENCIDO")
        for c in charges().query(IndexName="porEstado", KeyConditionExpression=Key("status").eq(estado)).get("Items", [])
        if _por_reintentar(c, "metafieldSync")
    ]


def renovar_qr(charge_id: str, qr_id: str, qr_string: str, expira: int) -> bool:
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET #s = :p, qrString = :q, expiresAt = :e, codiQrId = :id ADD codiQrIds :ids, renovaciones :uno",
        ConditionExpression="#s IN (:p, :v)",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":p": "PENDIENTE", ":v": "VENCIDO", ":q": qr_string, ":e": expira, ":id": qr_id, ":ids": {qr_id}, ":uno": 1,
        },
    ))


def reservar_consulta(charge_id: str, ahora: int, cada: int) -> bool:
    """Una consulta a pey por cobro cada `cada` segundos, aunque haya varias pestañas abiertas."""
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET ultimaConsulta = :a",
        ConditionExpression="attribute_not_exists(ultimaConsulta) OR ultimaConsulta <= :antes",
        ExpressionAttributeValues={":a": ahora, ":antes": ahora - cada},
    ))


def reservar_push(charge_id: str, ahora: int, cada: int, maximo: int) -> bool:
    """Máximo `maximo` cobros al celular por cargo y uno cada `cada` segundos."""
    return _condicional(lambda: charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="SET ultimoPush = :a ADD pushEnviados :uno",
        ConditionExpression=(
            "(attribute_not_exists(ultimoPush) OR ultimoPush <= :antes) "
            "AND (attribute_not_exists(pushEnviados) OR pushEnviados < :max)"
        ),
        ExpressionAttributeValues={":a": ahora, ":antes": ahora - cada, ":uno": 1, ":max": maximo},
    ))


def registrar_push(charge_id: str, transaction_id: str) -> None:
    charges().update_item(
        Key={"chargeId": charge_id},
        UpdateExpression="ADD pushIds :t",
        ExpressionAttributeValues={":t": {transaction_id}},
    )
