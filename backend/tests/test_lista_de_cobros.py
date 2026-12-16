"""Lista de cobros en la página de la app y el cobro al celular antes que el QR."""
from handlers import instalar, pay_api


def _c(numero, status="PENDIENTE", **extra):
    return {"numeroPedido": numero, "amount": "10.50", "status": status, "creado": 1_800_000_000 + numero} | extra


def test_totales_orden_y_estados():
    html = instalar.lista_de_cobros([
        _c(1, "PAGADO", transactionId="a", pushIds={"a"}, verificadoEnPey=True),
        _c(2, "PAGADO", transactionId="b", pagosDuplicados={"c"}),
        _c(3),
        _c(4, "VENCIDO"),
        _c(5, "CANCELADO", pagosPedidoCancelado={"d"}),
        _c(6, "MONTO_DISTINTO", pagosMontoDistinto={"e"}),
        _c(7, "CANCELADO"),
    ], "sesion")
    assert "<b>$21.00</b>cobrado" in html and "<b>2</b>pagados" in html
    assert "<b>2</b>en espera" in html and "<b>3</b>por revisar" in html
    assert "cobro al celular, confirmado dos veces" in html
    assert "Pagado 2 veces: devuelve 1" in html and "Pagado después de cancelar" in html
    assert html.index("#7<") < html.index("#1<")


def test_lista_vacia_y_limite():
    assert "Todavía no hay cobros" in instalar.lista_de_cobros([], "s")
    html = instalar.lista_de_cobros([_c(n) for n in range(1, 26)], "s")
    assert html.count("<tr><td>") == 20 and "20 más recientes de 25" in html


def test_la_lista_solo_trae_los_cobros_de_esa_tienda(monkeypatch):
    vistos = []
    monkeypatch.setattr(instalar, "leer_sesion", lambda valor, ahora: "panaderia")
    monkeypatch.setattr("yaquedo.secretos.pey_api_key", lambda shop: "x")
    monkeypatch.setattr("yaquedo.secretos.pey_webhook_secret", lambda shop: "x")
    monkeypatch.setattr("yaquedo.datos.cargos_de_tienda", lambda shop: vistos.append(shop) or [_c(9)])
    r = instalar.tienda({"pathParameters": {"sesion": "s"}, "requestContext": {"domainName": "api.ejemplo"}},
                        "GET /tienda/{sesion}", 1_800_000_000)
    assert vistos == ["panaderia"] and "#9<" in r["body"]


def test_el_cobro_al_celular_va_antes_que_el_qr():
    assert 0 < pay_api.PAGINA.index('id="push"') < pay_api.PAGINA.index('id="qr"')


def test_las_paginas_del_cliente_no_dejan_marcas_sin_reemplazar():
    for pagina in (pay_api.PAGINA, pay_api.PRIVACIDAD, pay_api.PREPARANDO):
        assert "__ESTILO__" not in pagina and "__ENCABEZADO__" not in pagina
