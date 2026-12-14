"""Token de admin de Shopify de cada tienda, renovado solo antes de vencer y si Shopify lo rechaza.

Dos orígenes:
- Tienda instalada con OAuth (cualquier tienda): token offline que vence en 1 h más refresh token de
  90 días (shopify.dev, authorization code grant con expiring=1). Se renueva con grant_type=refresh_token.
- Tienda de nuestra organización (la demo): client credentials, dura 24 h.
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


def _guardado(shop: str) -> dict:
    valor = secretos.obtener(_ruta(shop))
    if not valor:
        return {}
    try:
        d = json.loads(valor)
        return d if isinstance(d, dict) else {"token": valor}
    except ValueError:
        return {"token": valor}


def leer(shop: str) -> tuple[str | None, int]:
    """(token, vence). Un token cargado a mano, sin fecha, cuenta como vencido para renovarlo."""
    d = _guardado(shop)
    return d.get("token"), int(d.get("vence", 0))


def guardar_oauth(shop: str, r: dict, ahora: int) -> str:
    """Respuesta de /admin/oauth/access_token con expiring=1: access_token, expires_in, refresh_token,
    refresh_token_expires_in."""
    datos = {"token": r["access_token"], "vence": ahora + int(r.get("expires_in") or 3600)}
    if r.get("refresh_token"):
        datos |= {"refresh": r["refresh_token"],
                  "refreshVence": ahora + int(r.get("refresh_token_expires_in") or 7776000)}
    secretos.guardar(_ruta(shop), json.dumps(datos))
    return datos["token"]


def _pedir(dominio: str, client_id: str, secreto: str, **campos) -> dict:
    cuerpo = urllib.parse.urlencode({
        "client_id": client_id, "client_secret": secreto, **(campos or {"grant_type": "client_credentials"}),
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
    guardado = _guardado(shop)
    if guardado.get("refresh") and int(guardado.get("refreshVence", 0)) > ahora:
        try:
            r = _pedir(dominio, client_id, secreto, grant_type="refresh_token", refresh_token=guardado["refresh"])
            if r.get("access_token"):
                token = guardar_oauth(shop, r, ahora)
                log.info("token OAuth de Shopify renovado para %s", shop)
                return token
        except Exception:
            log.exception("no se pudo renovar con refresh token el de %s; la tienda tendrá que abrir la app", shop)
        return None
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
