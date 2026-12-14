"""Doble confirmación del pago, estado público, comisión de tarjeta no pagada y cobro rápido."""
import csv
import io
import json
import urllib.parse
from decimal import Decimal

from handlers import pay_api, sweeper
from test_admin import _admin, admin_listo  # noqa: F401
from test_handlers import _crear_cargo, _pey, externos  # noqa: F401
from test_instalar import _llamar, _sesion, oauth  # noqa: F401
from yaquedo import admin, datos, metricas, secretos


def _resultado(r):
    return json.loads(r["body"])["resultado"]


# Ventaja 2: el aviso no basta, pey lo confirma ------------------------------------------------

def test_aviso_firmado_y_confirmado_en_pey(externos):
    cargo = _crear_cargo()
    assert _resultado(_pey(cargo)) == "PAGADO"
    c = datos.obtener_cargo(cargo["chargeId"])
    assert c["origen"] == "webhook" and c["verificadoEnPey"] is True and c["registradoEn"] > 0
    assert externos["confirmar"] == ["t1"]


def test_si_pey_no_confirma_el_aviso_no_se_marca_y_el_barrido_lo_encuentra_despues(externos):
    cargo = _crear_cargo()
    externos["pey_confirma"] = {"status": "PENDING", "amountBreakdown": {"base": 0.01}}
    assert _resultado(_pey(cargo)) == "NO_CONFIRMADO_EN_PEY"
    assert datos.obtener_cargo(cargo["chargeId"])["status"] == "PENDIENTE" and externos["pagado"] == []
    externos["pey_tx"] = [{"id": "t1", "status": "PAID", "payableType": "API_CODI_QR", "payableId": cargo["codiQrId"],
                           "amount": 0.01, "amountBreakdown": {"base": 0.01},
                           "metadata": {"externalMetadata": {"shop": "demo", "orderId": cargo["orderId"],
                                                             "chargeId": cargo["chargeId"]}}}]
    sweeper.handler({}, None)
    c = datos.obtener_cargo(cargo["chargeId"])
    assert c["status"] == "PAGADO" and c["origen"] == "barrido" and c["verificadoEnPey"] is True


def test_monto_distinto_en_pey_tampoco_se_marca(externos):
    cargo = _crear_cargo()
    externos["pey_confirma"] = {"status": "PAID", "amountBreakdown": {"base": 5}}
    assert _resultado(_pey(cargo)) == "NO_CONFIRMADO_EN_PEY"


def test_si_pey_no_responde_vale_el_aviso_firmado_y_queda_anotado(externos, monkeypatch):
    def caida(*a):
        raise TimeoutError("pey")
    monkeypatch.setattr("yaquedo.pey.consultar_transaccion", caida)
    cargo = _crear_cargo()
    assert _resultado(_pey(cargo)) == "PAGADO"
    assert datos.obtener_cargo(cargo["chargeId"])["verificadoEnPey"] is False


def test_el_admin_dice_como_supimos_del_pago_y_la_comision_que_no_se_pago(admin_listo):
    cargo = _crear_cargo()
    admin_listo["t1"] = {"id": "t1", "status": "PAID", "amountBreakdown": {"base": 0.01}, "metadata": {}}
    _pey(cargo)
    v = _admin("5550001")[1]
    assert v["verificacion"] == {"origen": "webhook", "como": "Aviso firmado de pey", "confirmadoEnPey": True}
    assert v["comisionTarjetaNoPagada"] == "3.00"
    assert v["ahorro"]["pedidos"] == 1 and v["ahorro"]["comisionNoPagadaMxn"] == "3.00"
    assert "shopify.com/mx/precios" in v["ahorro"]["fuente"]


def test_csv_trae_como_supimos_y_la_comision(admin_listo):
    cargo = _crear_cargo()
    admin_listo["t1"] = {"id": "t1", "status": "PAID", "amountBreakdown": {"base": 0.01}, "metadata": {}}
    _pey(cargo)
    texto = admin.csv_de_pagos(datos.cargos_de_tienda("demo")).lstrip("\ufeff")
    fila = dict(zip(*list(csv.reader(io.StringIO(texto)))))
    assert fila["como_supimos_del_pago"] == "webhook" and fila["confirmado_en_pey"] == "sí"
    assert fila["comision_tarjeta_no_pagada_mxn"] == "3.00"


# Ventaja 5: la tarifa ----------------------------------------------------------------------

def test_comision_de_tarjeta():
    assert metricas.comision_tarjeta("0.01") == Decimal("3.00")
    assert metricas.comision_tarjeta("350") == Decimal("15.25")
    assert metricas.comision_tarjeta("1000") == Decimal("38.00")


def test_fechas_de_pey():
    assert metricas.segundos("2026-12-14T19:00:00Z") == 1797274800.0
    assert metricas.segundos("1797274800000") == 1797274800.0
    assert metricas.segundos(1797274800) == 1797274800.0
    assert metricas.segundos("") is None and metricas.segundos("ayer") is None


# Ventaja 1: estado público -------------------------------------------------------------------

def test_resumen_y_medianas():
    base = 1797274800
    cargos = [
        {"status": "PAGADO", "transactionId": "a", "amount": Decimal("0.01"), "creado": base - 40,
         "datePaid": "2026-12-14T19:00:00Z", "registradoEn": base + 2, "origen": "webhook", "verificadoEnPey": True,
         "codiQrIds": {"q1", "q2"}},
        {"status": "PAGADO", "transactionId": "b", "amount": Decimal("0.01"), "creado": base - 20,
         "datePaid": "2026-12-14T19:00:00Z", "registradoEn": base + 4, "origen": "consulta", "verificadoEnPey": True,
         "pagosDuplicados": {"x"}},
        {"status": "PENDIENTE", "amount": Decimal("0.01"), "creado": base, "codiQrIds": {"q3"}},
    ]
    r = metricas.resumen(cargos, [{"shopId": "a"}, {"shopId": "b", "estado": "DESINSTALADA"}])
    assert r["pedidosPagadosConCodi"] == 2 and r["montoCobradoMxn"] == "0.02"
    assert r["medianaSegundosDelQrAlPago"] == 30 and r["medianaSegundosDelBancoAlPedidoPagado"] == 3
    assert r["confirmadosEnPeyConConsultaPropia"] == 2 and r["rescatadosSinAviso"] == 1
    assert r["pagosDoblesDetectados"] == 1 and r["qrRenovados"] == 1 and r["tiendasConectadas"] == 1
    assert r["comisionDeTarjetaNoPagadaMxn"] == "6.00" and r["ultimoPago"] == "2026-12-14T19:00:00+00:00"


def test_pagina_de_estado_publica_sin_datos_de_nadie(externos):
    from handlers import estado
    estado._cache["r"] = None
    cargo = _crear_cargo()
    _pey(cargo)
    r = pay_api.handler({"routeKey": "GET /estado.json"}, None)
    assert r["statusCode"] == 200 and "max-age=30" in r["headers"]["Cache-Control"]
    cuerpo = r["body"]
    assert json.loads(cuerpo)["pedidosPagadosConCodi"] == 1
    for privado in (cargo["chargeId"], cargo["orderId"], "RASTREO-t1", "demo", "t1\""):
        assert privado not in cuerpo
    h = pay_api.handler({"routeKey": "GET /estado"}, None)
    assert h["statusCode"] == 200 and "pedidos pagados con CoDi" in h["body"] and cargo["chargeId"] not in h["body"]


# Ventaja 4: cobro rápido por WhatsApp ---------------------------------------------------------

def _con_pey(oauth, monkeypatch, creados):
    monkeypatch.setattr("yaquedo.sincronizar.crear_pedido",
                        lambda shop, concepto, monto: creados.append((shop, concepto, monto)) or ("777", 1050))
    s = _sesion(oauth)
    secretos.guardar("shops/nueva-tienda/pey_api_key", "llave")
    secretos.guardar("shops/nueva-tienda/pey_webhook_secret", "whsec_x")
    return s


def test_cobro_rapido_crea_pedido_cobro_y_link_para_whatsapp(oauth, monkeypatch):
    creados = []
    s = _con_pey(oauth, monkeypatch, creados)
    assert "Cobro rápido por WhatsApp" in _llamar("GET /tienda/{sesion}", path={"sesion": s})["body"]
    cuerpo = urllib.parse.urlencode({"accion": "cobro", "concepto": "Rosca  de Reyes", "monto": "350"})
    r = _llamar("POST /tienda/{sesion}", path={"sesion": s}, cuerpo=cuerpo)
    assert creados == [("nueva-tienda", "Rosca de Reyes", "350.00")]
    assert "pedido #1050" in r["body"] and "https://wa.me/?text=" in r["body"] and "/pagar/" in r["body"]
    c = datos.cargo_por_pedido("nueva-tienda", "777")
    assert c["status"] == "PENDIENTE" and str(c["amount"]) == "350.00" and c["numeroPedido"] == 1050


def test_cobro_rapido_rechaza_montos_malos(oauth, monkeypatch):
    creados = []
    s = _con_pey(oauth, monkeypatch, creados)
    for monto in ("0", "8000.01", "abc", "-5", "1.234"):
        cuerpo = urllib.parse.urlencode({"accion": "cobro", "concepto": "Pan", "monto": monto})
        assert "entre $0.01 y $8,000" in _llamar("POST /tienda/{sesion}", path={"sesion": s}, cuerpo=cuerpo)["body"]
    assert creados == []


def test_sin_llave_de_pey_no_hay_cobro_rapido(oauth):
    s = _sesion(oauth)
    assert "Cobro rápido por WhatsApp" not in _llamar("GET /tienda/{sesion}", path={"sesion": s})["body"]
