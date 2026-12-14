import json
import time

import boto3
import pytest

from handlers import sweeper
from test_handlers import _crear_cargo, _pey, _resultado, externos  # noqa: F401
from yaquedo import datos, secretos, shopify, sincronizar, token_shopify


def _con_client_id():
    boto3.client("ssm").put_parameter(Name="/yaquedo/app/shopify_client_id", Value="cid", Type="SecureString")


def _guardado():
    v = boto3.client("ssm").get_parameter(Name="/yaquedo/shops/demo/shopify_token", WithDecryption=True)
    return json.loads(v["Parameter"]["Value"])


@pytest.fixture
def grant(monkeypatch):
    pedidos = []

    def pedir(dominio, client_id, secreto):
        pedidos.append((dominio, client_id))
        return {"access_token": f"shpat_nuevo{len(pedidos)}", "expires_in": 86399}

    monkeypatch.setattr("yaquedo.token_shopify._pedir", pedir)
    return pedidos


def test_token_cargado_a_mano_se_renueva_y_se_guarda_con_fecha(aws, grant):
    _con_client_id()
    ahora = int(time.time())
    assert token_shopify.vigente("demo", "demo.myshopify.com", ahora) == "shpat_nuevo1"
    assert grant == [("demo.myshopify.com", "cid")]
    assert _guardado() == {"token": "shpat_nuevo1", "vence": ahora + 86399}
    secretos._cache.clear()
    assert token_shopify.vigente("demo", "demo.myshopify.com", ahora + 3600) == "shpat_nuevo1"
    assert len(grant) == 1


def test_token_se_renueva_dos_horas_antes_de_vencer(aws, grant):
    _con_client_id()
    ahora = int(time.time())
    token_shopify.vigente("demo", "demo.myshopify.com", ahora)
    assert token_shopify.vigente("demo", "demo.myshopify.com", ahora + 86399 - 7199) == "shpat_nuevo2"


def test_sin_client_id_usa_el_token_que_hay(aws, grant):
    assert token_shopify.vigente("demo", "demo.myshopify.com") == "shpat_falso"
    assert grant == []


def test_si_shopify_rechaza_el_token_se_renueva_y_se_reintenta(aws, grant, monkeypatch):
    _con_client_id()
    usados = []

    def marcar(dominio, token, *args):
        usados.append(token)
        if token != "shpat_nuevo2":
            raise shopify.TokenRechazado(dominio)

    monkeypatch.setattr("yaquedo.shopify.marcar_pagado", marcar)
    cargo = {"chargeId": "c1", "shop": "demo", "orderId": "1", "trackingKey": "k"}
    datos.crear_cargo(cargo | {"status": "PAGADO", "expiresAt": 0})
    assert sincronizar.pagado(cargo) == "OK"
    assert usados == ["shpat_nuevo1", "shpat_nuevo2"]


def test_el_barrido_renueva_el_token_aunque_no_haya_pedidos(aws, grant):
    _con_client_id()
    assert sweeper.handler({}, None)["tokensShopify"] == 1
    assert sweeper.handler({}, None)["tokensShopify"] == 0


def _tx(cargo, txn="tx-perdida", monto=0.01, status="PAID", shop="demo"):
    return {
        "id": txn, "status": status, "amount": monto, "amountBreakdown": {"base": monto},
        "payableType": "API_CODI_QR", "payableId": cargo["codiQrId"], "datePaid": 1797275104,
        "metadata": {"trackingKey": "RASTREO-PERDIDO",
                     "externalMetadata": {"shop": shop, "orderId": cargo["orderId"], "chargeId": cargo["chargeId"]}},
    }


def test_el_barrido_rescata_un_pago_cuyo_webhook_no_llego(externos):  # noqa: F811
    cargo = _crear_cargo()
    externos["pey_tx"] = [_tx(cargo)]
    assert sweeper.handler({}, None)["rescatados"] == 1
    guardado = datos.obtener_cargo(cargo["chargeId"])
    assert guardado["status"] == "PAGADO" and guardado["trackingKey"] == "RASTREO-PERDIDO"
    assert len(externos["pagado"]) == 1
    # El webhook llega tarde: no se toca el pedido otra vez.
    assert _resultado(_pey(cargo, txn="tx-perdida")) == "YA_PROCESADO"
    assert sweeper.handler({}, None)["rescatados"] == 0
    assert len(externos["pagado"]) == 1


def test_el_rescate_ignora_pendientes_otras_tiendas_y_qr_ajenos(externos):  # noqa: F811
    cargo = _crear_cargo()
    ajeno = _tx(cargo, txn="x2")
    ajeno["payableId"] = "otro-qr"
    externos["pey_tx"] = [_tx(cargo, status="PENDING"), _tx(cargo, txn="x1", shop="otra"), ajeno]
    sweeper.handler({}, None)
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "PENDIENTE"
    assert externos["pagado"] == []


def test_si_pey_falla_el_barrido_sigue(externos, monkeypatch):  # noqa: F811
    def falla(*a):
        raise RuntimeError("pey caído")

    monkeypatch.setattr("yaquedo.pey.transacciones", falla)
    _crear_cargo()
    r = sweeper.handler({}, None)
    assert r["rescatados"] == 0 and "vencidos" in r
