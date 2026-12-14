"""PR #10: bloque del pedido en el admin, autenticado con el ID token de Shopify."""
import base64
import hashlib
import hmac
import json

import pytest

from handlers import pay_api
from test_handlers import _crear_cargo, _pey, externos  # noqa: F401
from yaquedo import id_token

SECRETO = "shpss_prueba"
CLIENT_ID = "cliente-de-prueba"
AHORA = 1_800_000_000


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _jwt(secreto=SECRETO, alg="HS256", **cambios):
    c = {"iss": "https://demo.myshopify.com/admin", "dest": "https://demo.myshopify.com", "aud": CLIENT_ID,
         "sub": "1", "exp": AHORA + 60, "nbf": AHORA - 1, "iat": AHORA - 1, "jti": "x", "sid": "s"} | cambios
    cabeza = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    cuerpo = _b64(json.dumps(c).encode())
    firma = _b64(hmac.new(secreto.encode(), f"{cabeza}.{cuerpo}".encode(), hashlib.sha256).digest())
    return f"Bearer {cabeza}.{cuerpo}.{firma}"


def test_token_valido_da_la_tienda():
    assert id_token.verificar(_jwt(), SECRETO, CLIENT_ID, AHORA) == "demo"


@pytest.mark.parametrize("token", [
    _jwt(secreto="otro"),
    _jwt(alg="none"),
    _jwt(exp=AHORA - 60),
    _jwt(nbf=AHORA + 60),
    _jwt(aud="otra-app"),
    _jwt(dest="https://otra.myshopify.com"),
    _jwt(dest="https://evil.com", iss="https://evil.com/admin"),
    "Bearer basura",
    "",
])
def test_tokens_malos_se_rechazan(token):
    with pytest.raises(id_token.TokenInvalido):
        id_token.verificar(token, SECRETO, CLIENT_ID, AHORA)


@pytest.fixture
def admin_listo(externos, monkeypatch):
    monkeypatch.setattr("yaquedo.secretos.shopify_api_secret", lambda: SECRETO)
    monkeypatch.setattr("yaquedo.secretos.shopify_client_id", lambda: CLIENT_ID)
    monkeypatch.setattr("time.time", lambda: float(AHORA))
    txs = {}
    monkeypatch.setattr("yaquedo.pey.consultar_transaccion", lambda key, t: txs[t])
    monkeypatch.setattr("yaquedo.pey.consultar_qr", lambda key, q: {"items": []})
    return txs


def _admin(order_id, metodo="GET", auth=None):
    ruta = "/admin/orders/{orderId}" + ("/verify" if metodo == "POST" else "")
    r = pay_api.handler({"routeKey": f"{metodo} {ruta}", "pathParameters": {"orderId": order_id},
                         "headers": {"Authorization": auth if auth is not None else _jwt()},
                         "requestContext": {"domainName": "api.ejemplo"}}, None)
    return r["statusCode"], json.loads(r["body"])


def test_sin_sesion_de_shopify_es_401(admin_listo):
    _crear_cargo()
    assert _admin("5550001", auth="")[0] == 401


def test_pedido_de_otra_tienda_no_se_ve(admin_listo):
    _crear_cargo()
    otra = _jwt(dest="https://otra.myshopify.com", iss="https://otra.myshopify.com/admin")
    assert _admin("5550001", auth=otra)[0] == 404


def test_pendiente_trae_link_de_pago(admin_listo):
    _crear_cargo()
    codigo, v = _admin("gid://shopify/Order/5550001")
    assert codigo == 200 and v["estado"] == "PENDIENTE"
    assert v["linkDePago"].startswith("https://api.ejemplo/pagar/") and v["pagosDobles"] == []


def test_pago_doble_trae_datos_para_devolver_sin_guardarlos(admin_listo):
    cargo = _crear_cargo()
    admin_listo["t2"] = {"id": "t2", "status": "PAID", "amountBreakdown": {"base": 0.01}, "datePaid": "2026-12-14",
                         "metadata": {"clabe": "002180012345678901", "bankCode": "40002", "trackingKey": "RASTREO-t2"}}
    _pey(cargo, txn="t1", msg_id="m1")
    _pey(cargo, txn="t2", msg_id="m2")
    codigo, v = _admin("5550001")
    assert codigo == 200 and v["estado"] == "PAGADO" and v["linkDePago"] is None
    assert v["claveRastreo"] == "RASTREO-t1"
    assert v["pagosDobles"] == [{"disponible": True, "monto": 0.01, "fecha": "2026-12-14", "banco": "Banamex",
                                 "cuenta": "•••• 8901", "claveRastreo": "RASTREO-t2"}]
    guardado = json.dumps(pay_api.datos.obtener_cargo(cargo["chargeId"]), default=str)
    assert "002180012345678901" not in guardado and "8901" not in guardado


def test_verificar_con_pey_desde_el_admin(admin_listo, monkeypatch):
    cargo = _crear_cargo()
    pagado = {"id": "tx9", "status": "PAID", "amount": 0.01, "amountBreakdown": {"base": 0.01},
              "datePaid": "2026-12-14T19:00:00Z",
              "metadata": {"externalMetadata": {"shop": "demo", "orderId": cargo["orderId"],
                                                "chargeId": cargo["chargeId"]}, "trackingKey": "RASTREO-tx9"}}
    monkeypatch.setattr("yaquedo.pey.consultar_qr",
                        lambda key, q: {"items": [pagado] if q == cargo["codiQrId"] else []})
    monkeypatch.setattr("time.time", lambda: float(cargo["creado"]) + 30)
    assert _admin("5550001")[1]["estado"] == "PENDIENTE"   # GET no consulta a pey
    codigo, v = _admin("5550001", metodo="POST")
    assert codigo == 200 and v["estado"] == "PAGADO" and len(admin_listo) == 0
