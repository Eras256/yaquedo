"""PR #9: consulta a pey mientras el cliente espera, pagos dobles en la vista, límites de push y renovación."""
import json

import pytest

from handlers import pay_api
from test_handlers import _crear_cargo, _pey, externos  # noqa: F401
from yaquedo import datos, firmas


def _get(cargo):
    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    r = pay_api.handler({"routeKey": "GET /charges/{token}", "pathParameters": {"token": token}}, None)
    return r["statusCode"], json.loads(r["body"])


def _post(cargo, accion, cuerpo=None):
    token = firmas.firmar_token(cargo["chargeId"], "llave-de-tokens")
    r = pay_api.handler({"routeKey": f"POST /charges/{{token}}/{accion}", "pathParameters": {"token": token},
                         "body": json.dumps(cuerpo or {})}, None)
    return r["statusCode"], json.loads(r["body"])


def _tx_qr(cargo, txn="tx9", monto=0.01, status="PAID"):
    return {"id": txn, "status": status, "amount": monto, "amountBreakdown": {"base": monto},
            "datePaid": "2026-12-14T19:00:00Z",
            "metadata": {"externalMetadata": {"shop": "demo", "orderId": cargo["orderId"], "chargeId": cargo["chargeId"]},
                         "trackingKey": f"RASTREO-{txn}"}}


@pytest.fixture
def reloj(monkeypatch):
    estado = {"t": 0.0}
    monkeypatch.setattr("time.time", lambda: estado["t"])
    return estado


@pytest.fixture
def pey_qr(monkeypatch):
    por_qr = {}
    consultas = []

    def consultar_qr(api_key, qr):
        consultas.append(qr)
        return {"items": por_qr.get(qr, []), "nextToken": None}

    monkeypatch.setattr("yaquedo.pey.consultar_qr", consultar_qr)
    return por_qr, consultas


def test_webhook_perdido_se_marca_pagado_al_consultar_el_cobro(externos, reloj, pey_qr):
    por_qr, consultas = pey_qr
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    por_qr[cargo["codiQrId"]] = [_tx_qr(cargo)]

    reloj["t"] += 5          # todavía no: le damos 20 s al webhook
    assert _get(cargo)[1]["estado"] == "PENDIENTE" and consultas == []

    reloj["t"] += 30
    codigo, vista = _get(cargo)
    assert codigo == 200 and vista["estado"] == "PAGADO"
    assert len(externos["pagado"]) == 1
    # el webhook que llega tarde no marca dos veces
    assert json.loads(_pey(cargo, txn="tx9")["body"])["resultado"] == "YA_PROCESADO"


def test_una_consulta_cada_20_segundos_aunque_haya_varias_pestanas(externos, reloj, pey_qr):
    _, consultas = pey_qr
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    reloj["t"] += 25
    for _ in range(5):
        _get(cargo)
    assert len(consultas) == 1
    reloj["t"] += 21
    _get(cargo)
    assert len(consultas) == 2


def test_si_pey_falla_el_cliente_sigue_viendo_su_qr(externos, reloj, monkeypatch):
    from yaquedo.pey import ErrorPey

    def falla(*a):
        raise ErrorPey("caído")

    monkeypatch.setattr("yaquedo.pey.consultar_qr", falla)
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    reloj["t"] += 25
    codigo, vista = _get(cargo)
    assert codigo == 200 and vista["estado"] == "PENDIENTE" and vista["qrSvg"]


def test_pago_doble_se_ve_en_la_vista_del_cliente(externos, reloj, pey_qr):
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    _pey(cargo, txn="t1", msg_id="m1")
    _pey(cargo, txn="t2", msg_id="m2")
    vista = _get(cargo)[1]
    assert vista["estado"] == "PAGADO" and vista["pagosDobles"] == 1


def test_push_limitado_a_uno_por_minuto_y_tres_por_cobro(externos, reloj, monkeypatch):
    enviados = []
    monkeypatch.setattr("yaquedo.pey.crear_push",
                        lambda *a: enviados.append(a) or {"transactionId": f"p{len(enviados)}"})
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    tel = {"telefono": "5512345678"}
    assert _post(cargo, "push", tel)[0] == 200
    assert _post(cargo, "push", tel)[0] == 429
    reloj["t"] += 61
    assert _post(cargo, "push", tel)[0] == 200
    reloj["t"] += 61
    assert _post(cargo, "push", tel)[0] == 200
    reloj["t"] += 61
    assert _post(cargo, "push", tel)[0] == 429
    assert len(enviados) == 3
    # un número mal escrito no gasta un intento
    assert _post(cargo, "push", {"telefono": "123"})[0] == 400


def test_renovar_confirma_antes_con_pey_que_el_qr_viejo_no_se_pago(externos, reloj, pey_qr):
    por_qr, _ = pey_qr
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    por_qr[cargo["codiQrId"]] = [_tx_qr(cargo)]
    reloj["t"] = float(cargo["expiresAt"]) + 1
    codigo, vista = _post(cargo, "renew")
    assert codigo == 200 and vista["estado"] == "PAGADO"
    assert len(externos["qr"]) == 1      # no se creó un QR nuevo


def test_renovaciones_tienen_tope(externos, reloj, pey_qr, monkeypatch):
    monkeypatch.setattr(pay_api, "RENOVACIONES_MAXIMO", 2)
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    for _ in range(2):
        reloj["t"] = float(datos.obtener_cargo(cargo["chargeId"])["expiresAt"]) + 1
        assert _post(cargo, "renew")[0] == 200
    reloj["t"] = float(datos.obtener_cargo(cargo["chargeId"])["expiresAt"]) + 1
    codigo, cuerpo = _post(cargo, "renew")
    assert codigo == 429
    assert _get(cargo)[1]["renovacionesRestantes"] == 0


def test_transacciones_pendientes_de_pey_no_marcan_pagado(externos, reloj, pey_qr):
    por_qr, _ = pey_qr
    reloj["t"] = 1_000_000.0
    cargo = _crear_cargo()
    por_qr[cargo["codiQrId"]] = [_tx_qr(cargo, status="PENDING")]
    reloj["t"] += 25
    assert _get(cargo)[1]["estado"] == "PENDIENTE"
