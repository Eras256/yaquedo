"""PR #12: plazo de pago. Etiqueta a las N horas; cancelar solo si la tienda lo prendió."""
import pytest

from handlers import sweeper
from test_handlers import _crear_cargo, _pey, externos  # noqa: F401
from yaquedo import datos


@pytest.fixture
def shopify_sin_pago(externos, monkeypatch):
    llamadas = {"etiqueta": [], "cancelar": []}
    monkeypatch.setattr("yaquedo.shopify.marcar_sin_pago", lambda *a: llamadas["etiqueta"].append(a))
    monkeypatch.setattr("yaquedo.shopify.cancelar_sin_pago", lambda *a: llamadas["cancelar"].append(a))
    return llamadas


def _barrido_a(monkeypatch, cargo, horas):
    monkeypatch.setattr("time.time", lambda: float(cargo["creado"]) + horas * 3600 + 1)
    return sweeper.handler({}, None)


def test_a_las_48_horas_se_etiqueta_una_sola_vez_sin_cancelar(shopify_sin_pago, monkeypatch):
    cargo = _crear_cargo()
    assert _barrido_a(monkeypatch, cargo, 47)["sinPago"] == 0
    assert _barrido_a(monkeypatch, cargo, 48)["sinPago"] == 1
    assert _barrido_a(monkeypatch, cargo, 49)["sinPago"] == 0
    assert len(shopify_sin_pago["etiqueta"]) == 1 and shopify_sin_pago["cancelar"] == []
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "VENCIDO"   # el cobro sigue abierto


def test_cancelar_solo_si_la_tienda_lo_prende(shopify_sin_pago, monkeypatch):
    monkeypatch.setenv("CANCELAR_SIN_PAGO", "true")
    cargo = _crear_cargo()
    _barrido_a(monkeypatch, cargo, 48)
    assert len(shopify_sin_pago["cancelar"]) == 1


def test_plazo_configurable(shopify_sin_pago, monkeypatch):
    monkeypatch.setenv("PLAZO_PAGO_HORAS", "2")
    cargo = _crear_cargo()
    assert _barrido_a(monkeypatch, cargo, 2)["sinPago"] == 1


def test_pedido_pagado_nunca_se_marca(shopify_sin_pago, monkeypatch):
    cargo = _crear_cargo()
    _pey(cargo)
    assert _barrido_a(monkeypatch, cargo, 72)["sinPago"] == 0
    assert shopify_sin_pago["etiqueta"] == []


def test_un_pago_perdido_se_rescata_antes_de_llamarlo_sin_pago(shopify_sin_pago, monkeypatch):
    cargo = _crear_cargo()
    tx = {"id": "perdido", "status": "PAID", "payableType": "API_CODI_QR", "payableId": cargo["codiQrId"],
          "amount": 0.01, "amountBreakdown": {"base": 0.01},
          "metadata": {"externalMetadata": {"shop": "demo", "orderId": cargo["orderId"], "chargeId": cargo["chargeId"]}}}
    monkeypatch.setattr("yaquedo.pey.transacciones", lambda *a: {"items": [tx], "nextToken": None})
    r = _barrido_a(monkeypatch, cargo, 47.9)
    assert r["rescatados"] == 1 and r["sinPago"] == 0
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "PAGADO"


def test_si_shopify_falla_se_reintenta_en_el_siguiente_barrido(shopify_sin_pago, monkeypatch):
    def falla(*a):
        raise RuntimeError("Shopify caído")
    monkeypatch.setattr("yaquedo.shopify.marcar_sin_pago", falla)
    cargo = _crear_cargo()
    assert _barrido_a(monkeypatch, cargo, 48)["sinPago"] == 0
    monkeypatch.setattr("yaquedo.shopify.marcar_sin_pago", lambda *a: shopify_sin_pago["etiqueta"].append(a))
    assert _barrido_a(monkeypatch, cargo, 49)["sinPago"] == 1
