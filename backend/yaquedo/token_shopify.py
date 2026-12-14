"""Token de admin de Shopify por client credentials. Dura 24 h, así que se renueva solo:
antes de vencer (con margen de 2 h, desde el barrido o al usarlo) y si Shopify lo rechaza.
El token nunca se escribe en logs."""

import json
import logging
import time
import urllib.parse
import urllib.request

from . import secretos

log = logging.getLogger()

MARGEN = 2 * 3600


def _ruta(shop: str) -> str:
    return f"shops/{shop}/shopify_token"


def leer(shop: str) -> tuple[str | None, int]:
    """(token, vence). Un token cargado a mano, sin fecha, cuenta como vencido para renovarlo."""
    valor = secretos.obtener(_ruta(shop))
    if not valor:
        return None, 0
    try:
        d = json.loads(valor)
        return d.get("token"), int(d.get("vence", 0))
    except (ValueError, AttributeError):
        return valor, 0


def _pedir(dominio: str, client_id: str, secreto: str) -> dict:
    cuerpo = urllib.parse.urlencode({
        "client_id": client_id, "client_secret": secreto, "grant_type": "client_credentials",
    }).encode()
    req = urllib.request.Request(
        f"https://{dominio}/admin/oauth/access_token", data=cuerpo, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def renovar(shop: str, dominio: str, ahora: int | None = None) -> str | None:
    client_id, secreto = secretos.shopify_client_id(), secretos.shopify_api_secret()
    if not client_id or not secreto:
        return None
    ahora = ahora or int(time.time())
    try:
        r = _pedir(dominio, client_id, secreto)
    except Exception:
        log.exception("no se pudo renovar el token de Shopify de %s", shop)
        return None
    token = r.get("access_token")
    if not token:
        log.error("Shopify no devolvió token para %s", shop)
        return None
    vence = ahora + int(r.get("expires_in") or 86399)
    secretos.guardar(_ruta(shop), json.dumps({"token": token, "vence": vence}))
    log.info("token de Shopify renovado para %s, vence %s", shop, vence)
    return token


def vigente(shop: str, dominio: str, ahora: int | None = None) -> str | None:
    ahora = ahora or int(time.time())
    token, vence = leer(shop)
    if token and vence - MARGEN > ahora:
        return token
    return renovar(shop, dominio, ahora) or token
