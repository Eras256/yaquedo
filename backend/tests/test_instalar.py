"""PR #13: instalación en cualquier tienda con OAuth y alta de la llave de pey."""
import hashlib
import hmac
import json
import urllib.parse

import boto3
import pytest

from conftest import SECRETO_SHOPIFY
from handlers import instalar, pay_api
from test_handlers import _shopify, externos  # noqa: F401
from yaquedo import datos, secretos, token_shopify

AHORA = 1_800_000_000
DOMINIO = "nueva-tienda.myshopify.com"


@pytest.fixture
def oauth(externos, monkeypatch):
    monkeypatch.setattr("yaquedo.secretos.shopify_client_id", lambda: "cliente-de-prueba")
    monkeypatch.setattr("time.time", lambda: float(AHORA))
    cambios = []

    def cambiar(dominio, code):
        cambios.append((dominio, code))
        return {"access_token": "shpat_nuevo", "expires_in": 3600, "refresh_token": "shprt_nuevo",
                "refresh_token_expires_in": 7776000, "scope": "write_orders"}

    monkeypatch.setattr(instalar, "_cambiar_code", cambiar)
    return cambios


def _firmar(params: dict) -> dict:
    texto = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return params | {"hmac": hmac.new(SECRETO_SHOPIFY.encode(), texto.encode(), hashlib.sha256).hexdigest()}


def _llamar(ruta, query=None, path=None, cuerpo=None):
    return pay_api.handler({"routeKey": ruta, "queryStringParameters": query, "pathParameters": path or {},
                            "body": cuerpo, "requestContext": {"domainName": "api.ejemplo"}}, None)


def _instalar(oauth):
    r = _llamar("GET /app", {"shop": DOMINIO})
    assert r["statusCode"] == 302
    url = urllib.parse.urlparse(r["headers"]["Location"])
    q = dict(urllib.parse.parse_qsl(url.query))
    assert url.netloc == DOMINIO and url.path == "/admin/oauth/authorize"
    assert q["client_id"] == "cliente-de-prueba" and q["scope"] == "write_orders"
    assert q["redirect_uri"] == "https://api.ejemplo/auth/callback"
    return _firmar({"code": "codigo", "shop": DOMINIO, "state": q["state"], "timestamp": str(AHORA)})


def test_firma_de_shopify():
    p = _firmar({"shop": DOMINIO, "timestamp": "1"})
    assert instalar.firma_shopify_valida(p, SECRETO_SHOPIFY)
    assert not instalar.firma_shopify_valida(p | {"shop": "otra.myshopify.com"}, SECRETO_SHOPIFY)
    assert not instalar.firma_shopify_valida({"shop": DOMINIO}, SECRETO_SHOPIFY)


def test_sin_tienda_muestra_como_instalar(oauth):
    r = _llamar("GET /app", {"shop": "https://evil.com"})
    assert r["statusCode"] == 200 and "Instala Ya Quedó" in r["body"]


def test_instalacion_completa_guarda_token_que_vence_y_da_de_alta_la_tienda(oauth):
    callback = _instalar(oauth)
    r = _llamar("GET /auth/callback", callback)
    assert r["statusCode"] == 302 and r["headers"]["Location"].startswith("https://api.ejemplo/tienda/nueva-tienda.")
    assert oauth == [(DOMINIO, "codigo")]
    guardado = json.loads(secretos.obtener("shops/nueva-tienda/shopify_token"))
    assert guardado == {"token": "shpat_nuevo", "vence": AHORA + 3600, "refresh": "shprt_nuevo",
                        "refreshVence": AHORA + 7776000}
    assert datos.obtener_shop("nueva-tienda")["dominio"] == DOMINIO
    # el mismo state no sirve dos veces
    assert _llamar("GET /auth/callback", callback)["statusCode"] == 400


@pytest.mark.parametrize("cambio", [
    {"hmac": "0" * 64},
    {"state": "nonce.1.nueva-tienda.myshopify.com.firma"},
])
def test_callback_rechaza_firma_o_state_malos(oauth, cambio):
    callback = _instalar(oauth) | cambio
    assert _llamar("GET /auth/callback", callback)["statusCode"] == 400
    assert oauth == []


def test_state_de_otra_tienda_o_vencido(oauth, monkeypatch):
    callback = _instalar(oauth)
    otra = {k: v for k, v in callback.items() if k != "hmac"} | {"shop": "otra.myshopify.com"}
    assert _llamar("GET /auth/callback", _firmar(otra))["statusCode"] == 400
    monkeypatch.setattr("time.time", lambda: float(AHORA + instalar.VIGENCIA_STATE + 1))
    assert _llamar("GET /auth/callback", callback)["statusCode"] == 400


def test_abrir_la_app_instalada_con_firma_da_la_pagina_de_alta_y_sin_firma_vuelve_al_oauth(oauth):
    _llamar("GET /auth/callback", _instalar(oauth))
    r = _llamar("GET /app", _firmar({"shop": DOMINIO, "timestamp": str(AHORA)}))
    assert r["headers"]["Location"].startswith("https://api.ejemplo/tienda/")
    r = _llamar("GET /app", {"shop": DOMINIO})
    assert "/admin/oauth/authorize" in r["headers"]["Location"]


def _sesion(oauth):
    r = _llamar("GET /auth/callback", _instalar(oauth))
    return r["headers"]["Location"].rsplit("/", 1)[1]


def test_alta_de_la_llave_de_pey(oauth, monkeypatch):
    probadas = []
    monkeypatch.setattr("yaquedo.pey.transacciones", lambda llave, *a: probadas.append(llave) or {"items": []})
    s = _sesion(oauth)
    r = _llamar("GET /tienda/{sesion}", path={"sesion": s})
    assert r["statusCode"] == 200 and "https://api.ejemplo/webhooks/pey/nueva-tienda" in r["body"]
    assert "Falta" in r["body"]
    cuerpo = urllib.parse.urlencode({"pey_api_key": "pey_llave_real", "pey_webhook_secret": "whsec_abc"})
    r = _llamar("POST /tienda/{sesion}", path={"sesion": s}, cuerpo=cuerpo)
    assert r["statusCode"] == 200 and "Conectada" in r["body"] and "pey_llave_real" not in r["body"]
    assert probadas == ["pey_llave_real"]
    assert secretos.pey_api_key("nueva-tienda") == "pey_llave_real"
    assert secretos.pey_webhook_secret("nueva-tienda") == "whsec_abc"


def test_llave_que_pey_rechaza_no_se_guarda(oauth, monkeypatch):
    def rechaza(*a):
        raise RuntimeError("401")
    monkeypatch.setattr("yaquedo.pey.transacciones", rechaza)
    s = _sesion(oauth)
    cuerpo = urllib.parse.urlencode({"pey_api_key": "mala", "pey_webhook_secret": "whsec_abc"})
    r = _llamar("POST /tienda/{sesion}", path={"sesion": s}, cuerpo=cuerpo)
    assert "pey no aceptó" in r["body"] and secretos.pey_api_key("nueva-tienda") is None
    cuerpo = urllib.parse.urlencode({"pey_api_key": "x", "pey_webhook_secret": "sin-prefijo"})
    assert "whsec_" in _llamar("POST /tienda/{sesion}", path={"sesion": s}, cuerpo=cuerpo)["body"]


def test_sesion_falsa_o_vencida(oauth, monkeypatch):
    s = _sesion(oauth)
    assert _llamar("GET /tienda/{sesion}", path={"sesion": s.replace("nueva-tienda", "demo")})["statusCode"] == 403
    monkeypatch.setattr("time.time", lambda: float(AHORA + instalar.VIGENCIA_SESION + 1))
    assert _llamar("GET /tienda/{sesion}", path={"sesion": s})["statusCode"] == 403


def test_token_oauth_se_renueva_con_refresh_token(oauth, monkeypatch):
    _llamar("GET /auth/callback", _instalar(oauth))
    pedidos = []

    def pedir(dominio, client_id, secreto, **campos):
        pedidos.append(campos)
        return {"access_token": "shpat_2", "expires_in": 3600, "refresh_token": "shprt_2",
                "refresh_token_expires_in": 7776000}

    monkeypatch.setattr(token_shopify, "_pedir", pedir)
    assert token_shopify.vigente("nueva-tienda", DOMINIO, AHORA + 3000) == "shpat_2"
    assert pedidos == [{"grant_type": "refresh_token", "refresh_token": "shprt_nuevo"}]
    assert json.loads(secretos.obtener("shops/nueva-tienda/shopify_token"))["refresh"] == "shprt_2"


def test_desinstalar_borra_token_y_llaves(oauth):
    _llamar("GET /auth/callback", _instalar(oauth))
    secretos.guardar("shops/nueva-tienda/pey_api_key", "x")
    r = json.loads(_shopify("app/uninstalled", {}, webhook_id="u1")["body"])
    assert r["resultado"] == "DESINSTALADA"   # tienda "demo" del encabezado del webhook de prueba
    nombres = [p["Name"] for p in boto3.client("ssm").describe_parameters()["Parameters"]]
    assert "/yaquedo/shops/demo/shopify_token" not in nombres and "/yaquedo/shops/demo/pey_api_key" not in nombres
