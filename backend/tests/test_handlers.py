import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone

import boto3
import pytest
from standardwebhooks.webhooks import Webhook

from conftest import SECRETO_PEY, SECRETO_SHOPIFY
from handlers import pay_api, pey_webhook, shopify_webhooks, sweeper
from yaquedo import datos, firmas

PEDIDO = {
    "id": 5550001, "order_number": 1001, "total_price": "0.01", "currency": "MXN",
    "payment_gateway_names": ["Paga desde la app de tu banco (CoDi)"],
    "confirmation_number": "IKNYZAUIQ",
}


@pytest.fixture
def externos(aws, monkeypatch):
    llamadas = {"qr": [], "pagado": [], "duplicado": [], "monto": [], "token": []}
    contador = iter(range(1, 100))

    def crear_qr(api_key, monto, concepto, num_ref, exp, meta):
        llamadas["qr"].append({"monto": monto, "concepto": concepto, "numRef": num_ref, "exp": exp, "meta": meta})
        return {"id": f"qr{next(contador)}", "qrString": "codi-qr-string"}

    monkeypatch.setattr("yaquedo.pey.crear_qr", crear_qr)
    monkeypatch.setattr("yaquedo.shopify.marcar_pagado", lambda *a: llamadas["pagado"].append(a))
    monkeypatch.setattr("yaquedo.shopify.marcar_duplicado", lambda *a: llamadas["duplicado"].append(a))
    monkeypatch.setattr("yaquedo.shopify.marcar_monto_distinto", lambda *a: llamadas["monto"].append(a))
    monkeypatch.setattr("yaquedo.shopify.guardar_token", lambda *a: llamadas["token"].append(a))
    monkeypatch.setattr("yaquedo.pey.transacciones", lambda *a: {"items": llamadas.get("pey_tx", []), "nextToken": None})
    # Confirmación independiente del aviso: por defecto pey tiene la transacción PAGADA por el monto que llega.
    llamadas["confirmar"] = []

    def consultar_transaccion(api_key, transaction_id):
        llamadas["confirmar"].append(transaction_id)
        if "pey_confirma" in llamadas:
            return llamadas["pey_confirma"]
        return {"status": "PAID", "amountBreakdown": {"base": llamadas.get("monto_pey", 0.01)}}

    monkeypatch.setattr("yaquedo.pey.consultar_transaccion", consultar_transaccion)
    return llamadas


def _shopify(tema, payload, webhook_id="sh1", secreto=SECRETO_SHOPIFY):
    cuerpo = json.dumps(payload)
    firma = base64.b64encode(hmac.new(secreto.encode(), cuerpo.encode(), hashlib.sha256).digest()).decode()
    return shopify_webhooks.handler({"body": cuerpo, "headers": {
        "X-Shopify-Hmac-Sha256": firma, "X-Shopify-Topic": tema,
        "X-Shopify-Shop-Domain": "demo.myshopify.com", "X-Shopify-Webhook-Id": webhook_id,
    }}, None)


def _pey(cargo, txn="t1", monto=0.01, msg_id="msg1", secreto=SECRETO_PEY, shop="demo"):
    cuerpo = json.dumps({"type": "codi.qr.payment_received", "data": {
        "amount": monto, "codiQrId": cargo["codiQrId"], "transactionId": txn, "numRef": cargo["numRef"],
        "concept": "Pedido1001", "datePaid": "2026-12-13T19:00:00Z",
        "metadata": {"externalMetadata": {"shop": "demo", "orderId": cargo["orderId"], "chargeId": cargo["chargeId"]},
                     "trackingKey": f"RASTREO-{txn}"},
    }})
    ahora = datetime.now(tz=timezone.utc)
    return pey_webhook.handler({"pathParameters": {"shopId": shop}, "body": cuerpo, "headers": {
        "webhook-id": msg_id, "webhook-timestamp": str(int(ahora.timestamp())),
        "webhook-signature": Webhook(secreto).sign(msg_id, ahora, cuerpo),
    }}, None)


def _resultado(r):
    return json.loads(r["body"]).get("resultado")


def _crear_cargo():
    assert _shopify("orders/create", PEDIDO)["statusCode"] == 200
    return datos.cargo_por_pedido("demo", "5550001")


def test_orders_create_crea_cargo_con_num_ref_y_concepto_limpio(externos):
    cargo = _crear_cargo()
    assert cargo["status"] == "PENDIENTE" and cargo["numRef"] == "1001"
    qr = externos["qr"][0]
    assert qr["concepto"] == "Pedido 1001" and qr["numRef"] == "1001" and qr["exp"] == 900
    assert qr["meta"] == {"shop": "demo", "orderId": "5550001", "chargeId": cargo["chargeId"]}


def test_orders_create_repetido_u_otro_metodo_no_crea_otro_qr(externos):
    _crear_cargo()
    assert _resultado(_shopify("orders/create", PEDIDO)) == "REPETIDO"
    _shopify("orders/create", PEDIDO, webhook_id="sh2")
    assert len(externos["qr"]) == 1
    otro = PEDIDO | {"id": 2, "payment_gateway_names": ["shopify_payments"]}
    assert _resultado(_shopify("orders/create", otro, webhook_id="sh3")) == "OTRO_METODO"


def test_hmac_shopify_invalido(externos):
    assert _shopify("orders/create", PEDIDO, secreto="otro")["statusCode"] == 401


def test_pagado_y_reenvio_del_mismo_webhook(externos):
    cargo = _crear_cargo()
    assert _resultado(_pey(cargo)) == "PAGADO"
    assert _resultado(_pey(cargo)) == "REPETIDO"
    final = datos.obtener_cargo(cargo["chargeId"])
    assert final["status"] == "PAGADO" and final["trackingKey"] == "RASTREO-t1" and final["shopifySync"] == "OK"
    assert len(externos["pagado"]) == 1
    evento = boto3.resource("dynamodb").Table("webhook_events").get_item(Key={"webhookId": "msg1"})["Item"]
    assert evento["resultado"] == "PAGADO" and evento["shop"] == "demo"


def test_segundo_pago_al_mismo_qr_es_duplicado_y_no_marca_dos_veces(externos):
    cargo = _crear_cargo()
    _pey(cargo, txn="t1", msg_id="m1")
    assert _resultado(_pey(cargo, txn="t2", msg_id="m2")) == "DUPLICADO"
    assert _resultado(_pey(cargo, txn="t2", msg_id="m3")) == "YA_PROCESADO"
    assert len(externos["pagado"]) == 1 and len(externos["duplicado"]) == 1
    assert datos.obtener_cargo(cargo["chargeId"])["pagosDuplicados"] == {"t2"}


def test_monto_distinto_no_marca_pagado(externos):
    cargo = _crear_cargo()
    assert _resultado(_pey(cargo, monto=0.02)) == "MONTO_DISTINTO"
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "MONTO_DISTINTO"
    assert externos["pagado"] == [] and len(externos["monto"]) == 1


def test_firma_invalida_y_tienda_desconocida(externos):
    cargo = _crear_cargo()
    otro = "whsec_" + base64.b64encode(b"otro-secreto-de-prueba-32-bytes!").decode()
    assert _pey(cargo, secreto=otro)["statusCode"] == 401
    assert _pey(cargo, shop="nadie")["statusCode"] == 404
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "PENDIENTE"


def test_si_shopify_falla_el_barrido_reintenta(externos, monkeypatch):
    cargo = _crear_cargo()

    def falla(*a):
        raise RuntimeError("Shopify caído")

    monkeypatch.setattr("yaquedo.shopify.marcar_pagado", falla)
    assert _resultado(_pey(cargo)) == "PAGADO"
    assert datos.obtener_cargo(cargo["chargeId"])["shopifySync"] == "PENDIENTE"
    monkeypatch.setattr("yaquedo.shopify.marcar_pagado", lambda *a: externos["pagado"].append(a))
    assert sweeper.handler({}, None)["reintentos"] == 1
    assert datos.obtener_cargo(cargo["chargeId"])["shopifySync"] == "OK"


def test_barrido_vence_cargos_sin_pago_y_el_qr_se_renueva(externos, monkeypatch):
    cargo = _crear_cargo()
    monkeypatch.setattr("time.time", lambda: float(cargo["expiresAt"]) + 1)
    assert sweeper.handler({}, None)["vencidos"] == 1
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "VENCIDO"

    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    r = pay_api.handler({"routeKey": "POST /charges/{token}/renew", "pathParameters": {"token": token}}, None)
    assert r["statusCode"] == 200 and json.loads(r["body"])["estado"] == "PENDIENTE"
    assert datos.obtener_cargo(cargo["chargeId"])["codiQrIds"] == {"qr1", "qr2"}


def test_pay_api_por_token_firmado(externos):
    cargo = _crear_cargo()
    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    r = pay_api.handler({"routeKey": "GET /charges/{token}", "pathParameters": {"token": token}}, None)
    vista = json.loads(r["body"])
    assert vista["estado"] == "PENDIENTE" and vista["qrSvg"].startswith("data:image/svg+xml")
    malo = pay_api.handler({"routeKey": "GET /charges/{token}", "pathParameters": {"token": cargo["chargeId"]}}, None)
    assert malo["statusCode"] == 404
    pagina = pay_api.handler({"routeKey": "GET /pagar/{token}", "pathParameters": {"token": token}}, None)
    assert "Paga desde la app de tu banco" in pagina["body"]
    tel = pay_api.handler({"routeKey": "POST /charges/{token}/push", "pathParameters": {"token": token},
                           "body": json.dumps({"telefono": "123"})}, None)
    assert tel["statusCode"] == 400


def test_orders_create_escribe_el_token_en_el_metafield_una_sola_vez(externos):
    cargo = _crear_cargo()
    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    assert externos["token"] == [("demo.myshopify.com", "shpat_falso", "5550001", token)]
    assert datos.obtener_cargo(cargo["chargeId"])["metafieldSync"] == "OK"
    _shopify("orders/create", PEDIDO, webhook_id="sh2")
    assert sweeper.handler({}, None)["tokens"] == 0
    assert len(externos["token"]) == 1


def test_si_shopify_falla_el_barrido_reintenta_el_metafield(externos, monkeypatch):
    def falla(*a):
        raise RuntimeError("Shopify caído")

    monkeypatch.setattr("yaquedo.shopify.guardar_token", falla)
    cargo = _crear_cargo()
    assert cargo["status"] == "PENDIENTE"
    assert datos.obtener_cargo(cargo["chargeId"])["metafieldSync"] == "PENDIENTE"
    monkeypatch.setattr("yaquedo.shopify.guardar_token", lambda *a: externos["token"].append(a))
    assert sweeper.handler({}, None)["tokens"] == 1
    assert datos.obtener_cargo(cargo["chargeId"])["metafieldSync"] == "OK"
    assert sweeper.handler({}, None)["tokens"] == 0


def _sin_token_de_shopify():
    boto3.client("ssm").delete_parameter(Name="/yaquedo/shops/demo/shopify_token")
    from yaquedo import secretos
    secretos._cache.clear()


def _con_token_de_shopify():
    boto3.client("ssm").put_parameter(Name="/yaquedo/shops/demo/shopify_token", Value="shpat_falso", Type="SecureString")


def test_orders_create_da_de_alta_la_tienda_sola(externos):
    boto3.resource("dynamodb").Table("shops").delete_item(Key={"shopId": "demo"})
    cargo = _crear_cargo()
    tienda = datos.obtener_shop("demo")
    assert tienda["dominio"] == "demo.myshopify.com" and tienda["estado"] == "ACTIVA"
    assert datos.obtener_cargo(cargo["chargeId"])["metafieldSync"] == "OK"
    assert len(externos["token"]) == 1


def test_alta_no_pisa_datos_de_la_tienda(externos):
    boto3.resource("dynamodb").Table("shops").put_item(
        Item={"shopId": "demo", "dominio": "demo.myshopify.com", "alta": 1, "nota": "x"})
    _crear_cargo()
    tienda = datos.obtener_shop("demo")
    assert tienda["alta"] == 1 and tienda["nota"] == "x" and tienda["estado"] == "ACTIVA"


def test_sin_token_de_shopify_el_barrido_reintenta_el_metafield(externos):
    _sin_token_de_shopify()
    cargo = _crear_cargo()
    assert datos.obtener_cargo(cargo["chargeId"])["metafieldSync"] == "SIN_TIENDA"
    assert sweeper.handler({}, None)["tokens"] == 1
    assert externos["token"] == []
    _con_token_de_shopify()
    sweeper.handler({}, None)
    assert datos.obtener_cargo(cargo["chargeId"])["metafieldSync"] == "OK"
    assert len(externos["token"]) == 1


def test_sin_token_de_shopify_el_barrido_reintenta_marcar_pagado(externos):
    _sin_token_de_shopify()
    cargo = _crear_cargo()
    assert _resultado(_pey(cargo)) == "PAGADO"
    assert datos.obtener_cargo(cargo["chargeId"])["shopifySync"] == "SIN_TIENDA"
    _con_token_de_shopify()
    sweeper.handler({}, None)
    assert datos.obtener_cargo(cargo["chargeId"])["shopifySync"] == "OK"
    assert len(externos["pagado"]) == 1
    sweeper.handler({}, None)
    assert len(externos["pagado"]) == 1


def test_sin_tienda_viejo_ya_no_se_reintenta(externos, monkeypatch):
    _sin_token_de_shopify()
    cargo = _crear_cargo()
    monkeypatch.setattr("time.time", lambda: float(cargo["creado"]) + 8 * 24 * 3600)
    assert sweeper.handler({}, None)["tokens"] == 0


def _por_pedido(order_id, confirmacion, tienda="demo.myshopify.com"):
    params = {k: v for k, v in {"c": confirmacion, "t": tienda}.items() if v is not None}
    return pay_api.handler({"routeKey": "GET /charges/por-pedido/{orderGid}",
                            "pathParameters": {"orderGid": order_id}, "queryStringParameters": params}, None)


def test_por_pedido_coincide_devuelve_vista_y_token(externos):
    cargo = _crear_cargo()
    assert cargo["confirmationNumber"] == "IKNYZAUIQ"
    for order_id in ("5550001", "gid://shopify/Order/5550001", "gid://shopify/OrderIdentity/5550001"):
        r = _por_pedido(order_id, "iknyzauiq")
        vista = json.loads(r["body"])
        assert r["statusCode"] == 200, order_id
        assert vista["estado"] == "PENDIENTE" and vista["qrString"] == "codi-qr-string"
        assert vista["token"] == firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")


def test_por_pedido_no_coincide_es_404(externos):
    _crear_cargo()
    assert _por_pedido("5550001", "OTRONUMER")["statusCode"] == 404
    assert _por_pedido("5550001", None)["statusCode"] == 404
    assert _por_pedido("5550001", "IKNYZAUIQ", tienda="otra.myshopify.com")["statusCode"] == 404
    assert _por_pedido("5550001", "IKNYZAUIQ", tienda=None)["statusCode"] == 404


def test_por_pedido_todavia_no_existe_es_404(externos):
    r = _por_pedido("5550001", "IKNYZAUIQ")
    assert r["statusCode"] == 404 and "token" not in json.loads(r["body"])


def test_pagina_por_pedido_redirige_o_espera(externos):
    evento = lambda: pay_api.handler({"routeKey": "GET /pagar/por-pedido/{orderGid}",
                                      "pathParameters": {"orderGid": "5550001"},
                                      "queryStringParameters": {"c": "IKNYZAUIQ", "t": "demo.myshopify.com"}}, None)
    espera = evento()
    assert espera["statusCode"] == 200 and "Preparando tu cobro" in espera["body"]
    cargo = _crear_cargo()
    r = evento()
    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    assert r["statusCode"] == 302 and r["headers"]["Location"] == f"../../pagar/{token}"
