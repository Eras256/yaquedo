import json
from decimal import Decimal

from yaquedo.conciliacion import Resultado, conciliar, estado_por_barrido, extraer_pago
from yaquedo.util import concepto, num_ref


def _evento(charge_id="c1", monto=0.01, qr="qr1", txn="t1", ext=None, concepto_txt="Pedido1001"):
    return {
        "type": "codi.qr.payment_received",
        "data": {
            "amount": monto,
            "codiQrId": qr,
            "transactionId": txn,
            "numRef": "1001",
            "concept": concepto_txt,
            "datePaid": "2026-12-13T19:00:00Z",
            "metadata": {
                "externalMetadata": ext if ext is not None else {"shop": "demo", "orderId": "1", "chargeId": charge_id},
                "trackingKey": "RASTREO123",
            },
        },
    }


def _cargo(status="PENDIENTE", monto="0.01", qrs=("qr1",), txn=None, duplicados=()):
    c = {"chargeId": "c1", "shop": "demo", "status": status, "amount": Decimal(monto), "codiQrIds": set(qrs)}
    if txn:
        c["transactionId"] = txn
    if duplicados:
        c["pagosDuplicados"] = set(duplicados)
    return c


def test_pagado():
    pago = extraer_pago(_evento())
    assert pago.charge_id == "c1" and pago.tracking_key == "RASTREO123"
    assert conciliar(_cargo(), pago) == Resultado.PAGADO


def test_duplicado_segundo_pago_al_mismo_qr():
    pago = extraer_pago(_evento(txn="t2"))
    assert conciliar(_cargo(status="PAGADO", txn="t1"), pago) == Resultado.DUPLICADO


def test_mismo_pago_reenviado_no_es_duplicado():
    assert conciliar(_cargo(status="PAGADO", txn="t1"), extraer_pago(_evento(txn="t1"))) == Resultado.YA_PROCESADO
    cargo = _cargo(status="PAGADO", txn="t1", duplicados=("t2",))
    assert conciliar(cargo, extraer_pago(_evento(txn="t2"))) == Resultado.YA_PROCESADO


def test_vencido_por_barrido():
    assert estado_por_barrido(_cargo() | {"expiresAt": 100}, ahora=101) == "VENCIDO"
    assert estado_por_barrido(_cargo() | {"expiresAt": 100}, ahora=99) is None
    assert estado_por_barrido(_cargo(status="PAGADO", txn="t1") | {"expiresAt": 100}, ahora=101) is None


def test_pago_que_llega_tarde_a_un_cargo_vencido_si_se_concilia():
    assert conciliar(_cargo(status="VENCIDO"), extraer_pago(_evento())) == Resultado.PAGADO


def test_monto_distinto():
    assert conciliar(_cargo(), extraer_pago(_evento(monto=0.02))) == Resultado.MONTO_DISTINTO
    assert conciliar(_cargo(monto="10"), extraer_pago(_evento(monto="10.00"))) == Resultado.PAGADO


def test_desconocido():
    assert conciliar(None, extraer_pago(_evento())) == Resultado.DESCONOCIDO
    assert conciliar(_cargo(), extraer_pago(_evento(qr="qr-de-otro"))) == Resultado.DESCONOCIDO


def test_no_concilia_por_concepto():
    pago = extraer_pago(_evento(ext={}, concepto_txt="Pedido c1"))
    assert pago.charge_id is None
    assert conciliar(None, pago) == Resultado.DESCONOCIDO


def test_external_metadata_como_texto_json():
    ext = json.dumps({"shop": "demo", "orderId": "1", "chargeId": "c1"})
    assert extraer_pago(_evento(ext=ext)).charge_id == "c1"


def test_evento_push_sin_codi_qr_id():
    ev = _evento()
    ev["type"] = "codi.pn.payment_received"
    del ev["data"]["codiQrId"]
    assert conciliar(_cargo(), extraer_pago(ev)) == Resultado.PAGADO


def test_num_ref_siempre_de_1_a_7_digitos():
    assert num_ref(1001) == "1001"
    assert num_ref(123456789) == "3456789"
    assert num_ref(10_000_000) == "1"
    assert num_ref(0) == "1"


def test_concepto_sin_guiones_ni_simbolos():
    assert concepto("Pedido #1001") == "Pedido 1001"
    assert concepto("pey-hackathon ñandú!") == "peyhackathon nandu"
    assert len(concepto("x" * 60)) == 40
