"""Admin GraphQL de Shopify: marcar pagado, etiquetas y nota."""

import json
import os
import urllib.error
import urllib.request


class TokenRechazado(Exception):
    """Shopify respondió 401: el token venció o lo revocaron."""


def _version() -> str:
    return os.environ.get("SHOPIFY_API_VERSION", "2026-10")


def graphql(dominio: str, token: str, query: str, variables: dict) -> dict:
    req = urllib.request.Request(
        f"https://{dominio}/admin/api/{_version()}/graphql.json",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        method="POST",
        headers={"X-Shopify-Access-Token": token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            respuesta = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise TokenRechazado(dominio) from e
        raise
    if respuesta.get("errors"):
        raise RuntimeError(f"Shopify: {respuesta['errors']}")
    for nombre, valor in (respuesta.get("data") or {}).items():
        if isinstance(valor, dict) and valor.get("userErrors"):
            raise RuntimeError(f"Shopify {nombre}: {valor['userErrors']}")
    return respuesta["data"]


def _gid(order_id: str) -> str:
    return order_id if order_id.startswith("gid://") else f"gid://shopify/Order/{order_id}"


def _agregar_nota(dominio: str, token: str, gid: str, linea: str) -> None:
    actual = graphql(dominio, token, "query($id: ID!) { order(id: $id) { note } }", {"id": gid})
    nota = ((actual.get("order") or {}).get("note") or "").strip()
    nota = f"{nota}\n{linea}".strip()
    graphql(
        dominio, token,
        "mutation($input: OrderInput!) { orderUpdate(input: $input) { userErrors { field message } } }",
        {"input": {"id": gid, "note": nota}},
    )


def _etiquetar(dominio: str, token: str, gid: str, etiqueta: str) -> None:
    graphql(
        dominio, token,
        "mutation($id: ID!, $tags: [String!]!) { tagsAdd(id: $id, tags: $tags) { userErrors { field message } } }",
        {"id": gid, "tags": [etiqueta]},
    )


def guardar_token(dominio: str, token: str, order_id: str, cobro_token: str) -> None:
    """La extensión de "Gracias" lee $app.cobro_token del pedido; $app exige el token de esta misma app."""
    graphql(
        dominio, token,
        "mutation($m: [MetafieldsSetInput!]!) { metafieldsSet(metafields: $m) { userErrors { field message code } } }",
        {"m": [{
            "ownerId": _gid(order_id), "namespace": "$app", "key": "cobro_token",
            "type": "single_line_text_field", "value": cobro_token,
        }]},
    )


def marcar_pagado(dominio: str, token: str, order_id: str, tracking_key: str) -> None:
    gid = _gid(order_id)
    graphql(
        dominio, token,
        "mutation($input: OrderMarkAsPaidInput!) { orderMarkAsPaid(input: $input) { userErrors { field message } } }",
        {"input": {"id": gid}},
    )
    _etiquetar(dominio, token, gid, "codi-pagado")
    _agregar_nota(dominio, token, gid, f"Pagado con CoDi. Clave de rastreo: {tracking_key or 'sin dato'}")


def marcar_duplicado(dominio: str, token: str, order_id: str, transaction_id: str, tracking_key: str) -> None:
    gid = _gid(order_id)
    _etiquetar(dominio, token, gid, "codi-pago-duplicado")
    _agregar_nota(
        dominio, token, gid,
        f"Pago CoDi DUPLICADO (transacción {transaction_id}, rastreo {tracking_key or 'sin dato'}). "
        "Devolver por SPEI al cliente.",
    )


def marcar_pago_cancelado(dominio: str, token: str, order_id: str, monto, tracking_key: str) -> None:
    gid = _gid(order_id)
    _etiquetar(dominio, token, gid, "codi-pago-pedido-cancelado")
    _agregar_nota(dominio, token, gid,
                  f"Pago CoDi de {monto} a un pedido CANCELADO (rastreo {tracking_key or 'sin dato'}). "
                  "Devolver por SPEI al cliente.")


def marcar_sin_pago(dominio: str, token: str, order_id: str, horas: int) -> None:
    gid = _gid(order_id)
    _etiquetar(dominio, token, gid, "codi-sin-pago")
    _agregar_nota(dominio, token, gid, f"Sin pago CoDi en {horas} h. El cobro sigue abierto por si el cliente paga.")


def cancelar_sin_pago(dominio: str, token: str, order_id: str, horas: int) -> None:
    """orderCancel (Admin GraphQL 2026-10): orderId, reason y restock obligatorios; asíncrono e irreversible."""
    r = graphql(
        dominio, token,
        "mutation($id: ID!, $nota: String) { orderCancel(orderId: $id, reason: DECLINED, restock: true, "
        "notifyCustomer: false, staffNote: $nota) { orderCancelUserErrors { field message code } } }",
        {"id": _gid(order_id), "nota": f"Ya Quedó: sin pago CoDi en {horas} h"},
    )
    errores = (r.get("orderCancel") or {}).get("orderCancelUserErrors")
    if errores:
        raise RuntimeError(f"Shopify orderCancel: {errores}")


def marcar_monto_distinto(dominio: str, token: str, order_id: str, monto, tracking_key: str) -> None:
    gid = _gid(order_id)
    _etiquetar(dominio, token, gid, "codi-monto-distinto")
    _agregar_nota(dominio, token, gid, f"Pago CoDi por monto distinto: {monto} (rastreo {tracking_key or 'sin dato'}).")


def crear_pedido(dominio: str, token: str, concepto: str, monto: str) -> tuple[str, int]:
    """Cobro rápido: un pedido pendiente de pago, sin envío, para cobrar por WhatsApp sin carrito.
    Devuelve (id numérico del pedido, número del pedido)."""
    datos = graphql(
        dominio, token,
        """mutation($order: OrderCreateOrderInput!, $options: OrderCreateOptionsInput) {
          orderCreate(order: $order, options: $options) {
            order { id name legacyResourceId }
            userErrors { field message }
          }
        }""",
        {"order": {
            "currency": "MXN", "financialStatus": "PENDING",
            "lineItems": [{"title": concepto, "quantity": 1, "requiresShipping": False, "taxable": False,
                           "priceSet": {"shopMoney": {"amount": monto, "currencyCode": "MXN"}}}],
            "tags": ["codi-cobro-rapido"],
            "note": "Cobro rápido de Ya Quedó: link de pago con CoDi para mandar por WhatsApp, correo o SMS.",
         },
         "options": {"sendReceipt": False, "inventoryBehaviour": "BYPASS"}},
    )
    pedido = datos["orderCreate"]["order"]
    numero = int("".join(ch for ch in pedido["name"] if ch.isdigit()) or 0)
    return str(pedido["legacyResourceId"]), numero
