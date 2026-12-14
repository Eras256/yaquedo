"""PR #11: pedidos cancelados, pagos que llegan después, compartir el link y CSV de contabilidad."""
import csv
import io
import json

import pytest

from handlers import pay_api, sweeper
from test_admin import AHORA, _admin, _jwt, admin_listo  # noqa: F401
from test_handlers import PEDIDO, _crear_cargo, _pey, _shopify, externos  # noqa: F401
from yaquedo import admin, datos


def _cancelar(webhook_id="c1"):
    return json.loads(_shopify("orders/cancelled", {"id": PEDIDO["id"]}, webhook_id=webhook_id)["body"])["resultado"]


def test_cancelar_cierra_el_cobro_y_ya_no_da_qr_ni_push(externos):
    cargo = _crear_cargo()
    assert _cancelar() == "COBRO_CERRADO"
    c = datos.obtener_cargo(cargo["chargeId"])
    assert c["status"] == "CANCELADO" and c["pedidoCancelado"]
    from yaquedo import firmas
    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    r = pay_api.handler({"routeKey": "POST /charges/{token}/renew", "pathParameters": {"token": token}}, None)
    assert r["statusCode"] == 409
    r = pay_api.handler({"routeKey": "POST /charges/{token}/push", "pathParameters": {"token": token},
                         "body": json.dumps({"telefono": "5512345678"})}, None)
    assert r["statusCode"] == 409


def test_pago_a_pedido_cancelado_se_anota_para_devolver_y_no_se_marca_pagado(externos, monkeypatch):
    marcados = []
    monkeypatch.setattr("yaquedo.shopify.marcar_pago_cancelado", lambda *a: marcados.append(a))
    cargo = _crear_cargo()
    _cancelar()
    assert json.loads(_pey(cargo, txn="tarde")["body"])["resultado"] == "PEDIDO_CANCELADO"
    assert json.loads(_pey(cargo, txn="tarde", msg_id="otro")["body"])["resultado"] == "YA_PROCESADO"
    c = datos.obtener_cargo(cargo["chargeId"])
    assert c["status"] == "CANCELADO" and c["pagosPedidoCancelado"] == {"tarde"}
    assert externos["pagado"] == [] and len(marcados) == 1


def test_cancelar_un_pedido_ya_pagado_solo_lo_anota(externos):
    cargo = _crear_cargo()
    _pey(cargo)
    assert _cancelar() == "YA_PAGADO_ANOTADO"
    c = datos.obtener_cargo(cargo["chargeId"])
    assert c["status"] == "PAGADO" and c["pedidoCancelado"]


def test_cancelar_pedido_sin_cobro(externos):
    assert _cancelar() == "SIN_COBRO"


def test_el_barrido_rescata_pagos_perdidos_de_pedidos_cancelados(externos, monkeypatch):
    marcados = []
    monkeypatch.setattr("yaquedo.shopify.marcar_pago_cancelado", lambda *a: marcados.append(a))
    cargo = _crear_cargo()
    _cancelar()
    externos["pey_tx"] = [{"id": "perdido", "status": "PAID", "payableType": "API_CODI_QR",
                           "payableId": cargo["codiQrId"], "amount": 0.01, "amountBreakdown": {"base": 0.01},
                           "metadata": {"externalMetadata": {"shop": "demo", "orderId": cargo["orderId"],
                                                             "chargeId": cargo["chargeId"]}}}]
    sweeper.handler({}, None)
    assert datos.obtener_cargo(cargo["chargeId"])["pagosPedidoCancelado"] == {"perdido"}
    assert len(marcados) == 1


def test_admin_comparte_el_link_por_whatsapp_correo_y_sms(admin_listo):
    _crear_cargo()
    codigo, v = _admin("5550001")
    assert codigo == 200
    c = v["compartir"]
    assert c["whatsapp"].startswith("https://wa.me/?text=") and c["correo"].startswith("mailto:?subject=")
    assert c["sms"].startswith("sms:?&body=")
    assert v["linkDePago"] in c["texto"] and "#1001" in c["texto"]


def test_admin_trae_el_pago_principal_para_el_cep(admin_listo):
    cargo = _crear_cargo()
    admin_listo["t1"] = {"id": "t1", "status": "PAID", "amountBreakdown": {"base": 0.01}, "datePaid": "2026-12-14T19:00:00Z",
                         "metadata": {"clabe": "002180012345678901", "bankCode": "40002", "trackingKey": "RASTREO-t1"}}
    _pey(cargo)
    v = _admin("5550001")[1]
    assert v["pago"]["banco"] == "Banamex" and v["pago"]["claveRastreo"] == "RASTREO-t1"
    assert v["compartir"] is None and v["linkDePago"] is None


def test_csv_con_enlace_firmado_que_vence(admin_listo):
    cargo = _crear_cargo()
    _pey(cargo)
    r = pay_api.handler({"routeKey": "POST /admin/export", "headers": {"authorization": _jwt()},
                         "requestContext": {"domainName": "api.ejemplo"}}, None)
    url = json.loads(r["body"])["url"]
    assert url.startswith("https://api.ejemplo/admin/export/demo.")
    firma = url.rsplit("/", 1)[1]
    r = pay_api.handler({"routeKey": "GET /admin/export/{firma}", "pathParameters": {"firma": firma}}, None)
    assert r["statusCode"] == 200 and "attachment" in r["headers"]["Content-Disposition"]
    filas = list(csv.reader(io.StringIO(r["body"].lstrip("\ufeff"))))
    assert filas[0] == admin.COLUMNAS and filas[1][0] == "1001" and filas[1][2] == "PAGADO"
    assert filas[1][4] == "RASTREO-t1"
    # alterado o vencido: no
    assert pay_api.handler({"routeKey": "GET /admin/export/{firma}",
                            "pathParameters": {"firma": firma.replace("demo", "otra")}}, None)["statusCode"] == 404
    assert admin.leer_enlace_csv(firma, "llave-de-tokens", AHORA + admin.VIGENCIA_CSV + 1) is None


def test_csv_sin_sesion_es_401(admin_listo):
    r = pay_api.handler({"routeKey": "POST /admin/export", "headers": {}}, None)
    assert r["statusCode"] == 401
