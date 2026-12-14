"""ID token de Shopify que el bloque del admin manda solo en cada fetch a nuestro backend.

Según shopify.dev/docs/apps/build/authentication-authorization/id-tokens: HS256 con el client
secret de la app; exp en el futuro, nbf en el pasado, aud = client_id, dest = https://<tienda>,
iss = dest + "/admin". Dura un minuto."""

import base64
import hashlib
import hmac
import json
import re

TOLERANCIA = 10  # segundos de diferencia de reloj
DESTINO = re.compile(r"^https://([a-z0-9][a-z0-9-]*)\.myshopify\.com$")


class TokenInvalido(Exception):
    pass


def _b64(parte: str) -> bytes:
    return base64.urlsafe_b64decode(parte + "=" * (-len(parte) % 4))


def verificar(autorizacion: str, secreto: str, client_id: str, ahora: int) -> str:
    """Devuelve el id de la tienda (lo que va antes de .myshopify.com) o lanza TokenInvalido."""
    if not secreto or not client_id:
        raise TokenInvalido("falta configurar la app")
    token = (autorizacion or "").removeprefix("Bearer ").strip()
    try:
        cabeza, cuerpo, firma = token.split(".")
        if json.loads(_b64(cabeza)).get("alg") != "HS256":
            raise TokenInvalido("algoritmo")
        esperada = hmac.new(secreto.encode(), f"{cabeza}.{cuerpo}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(esperada, _b64(firma)):
            raise TokenInvalido("firma")
        c = json.loads(_b64(cuerpo))
    except TokenInvalido:
        raise
    except (ValueError, TypeError, AttributeError):
        raise TokenInvalido("formato")
    if not isinstance(c, dict):
        raise TokenInvalido("formato")
    if int(c.get("exp", 0)) + TOLERANCIA < ahora or int(c.get("nbf", 0)) - TOLERANCIA > ahora:
        raise TokenInvalido("vencido")
    aud = c.get("aud")
    if aud != client_id and not (isinstance(aud, list) and client_id in aud):
        raise TokenInvalido("audiencia")
    destino = str(c.get("dest", ""))
    m = DESTINO.match(destino)
    if not m or c.get("iss") != f"{destino}/admin":
        raise TokenInvalido("tienda")
    return m.group(1)
