import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest
from standardwebhooks.webhooks import Webhook

from yaquedo.firmas import (
    FirmaInvalida,
    firmar_token,
    leer_token,
    verificar_pey,
    verificar_shopify,
)

SECRETO = "whsec_" + base64.b64encode(b"secreto-de-prueba-32-bytes-aaaaa").decode()
CUERPO = json.dumps({"type": "codi.qr.payment_received", "data": {"amount": 0.01}}).encode()


def _headers(cuerpo=CUERPO, msg_id="msg_1", cuando=None, secreto=SECRETO):
    cuando = cuando or datetime.now(tz=timezone.utc)
    firma = Webhook(secreto).sign(msg_id, cuando, cuerpo)
    return {
        "webhook-id": msg_id,
        "webhook-timestamp": str(int(cuando.timestamp())),
        "webhook-signature": firma,
    }


def test_firma_valida_devuelve_el_payload():
    assert verificar_pey(CUERPO, _headers(), SECRETO)["data"]["amount"] == 0.01


def test_headers_en_mayusculas_tambien_valen():
    h = {k.title(): v for k, v in _headers().items()}
    assert verificar_pey(CUERPO, h, SECRETO)["type"] == "codi.qr.payment_received"


def test_cuerpo_alterado_se_rechaza():
    h = _headers()
    alterado = CUERPO.replace(b"0.01", b"9.99")
    with pytest.raises(FirmaInvalida):
        verificar_pey(alterado, h, SECRETO)


def test_secreto_distinto_se_rechaza():
    otro = "whsec_" + base64.b64encode(b"otro-secreto-de-prueba-32-bytes!").decode()
    with pytest.raises(FirmaInvalida):
        verificar_pey(CUERPO, _headers(secreto=otro), SECRETO)


def test_repetido_con_timestamp_viejo_se_rechaza():
    viejo = datetime.now(tz=timezone.utc) - timedelta(minutes=10)
    with pytest.raises(FirmaInvalida):
        verificar_pey(CUERPO, _headers(cuando=viejo), SECRETO)


def test_sin_headers_se_rechaza():
    with pytest.raises(FirmaInvalida):
        verificar_pey(CUERPO, {}, SECRETO)


def test_hmac_shopify_valido_y_alterado():
    secreto = "shpss_prueba"
    cuerpo = b'{"id": 1}'
    firma = base64.b64encode(hmac.new(secreto.encode(), cuerpo, hashlib.sha256).digest()).decode()
    assert verificar_shopify(cuerpo, firma, secreto)
    assert not verificar_shopify(b'{"id": 2}', firma, secreto)
    assert not verificar_shopify(cuerpo, None, secreto)


def test_token_de_cargo_firmado():
    token = firmar_token("abc123", "llave")
    assert leer_token(token, "llave") == "abc123"
    with pytest.raises(FirmaInvalida):
        leer_token(token, "otra-llave")
    with pytest.raises(FirmaInvalida):
        leer_token("abc124." + token.split(".")[1], "llave")
    with pytest.raises(FirmaInvalida):
        leer_token("sin-punto", "llave")
