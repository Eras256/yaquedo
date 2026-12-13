import base64
import binascii
import hashlib
import hmac

from standardwebhooks.webhooks import EmptyWebhookSecretError, Webhook, WebhookVerificationError


class FirmaInvalida(Exception):
    pass


def verificar_pey(cuerpo: bytes | str, headers: dict, secreto: str) -> dict:
    """Standard Webhooks sobre el cuerpo crudo; rechaza timestamps fuera de ±5 min."""
    try:
        return Webhook(secreto).verify(cuerpo, headers)
    except (WebhookVerificationError, EmptyWebhookSecretError, binascii.Error, ValueError) as e:
        raise FirmaInvalida(str(e)) from e


def verificar_shopify(cuerpo: bytes, firma: str | None, secreto: str) -> bool:
    if not firma:
        return False
    esperada = base64.b64encode(hmac.new(secreto.encode(), cuerpo, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(esperada, firma)


def _firma_token(charge_id: str, llave: str) -> str:
    digest = hmac.new(llave.encode(), charge_id.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")[:32]


def firmar_token(charge_id: str, llave: str) -> str:
    return f"{charge_id}.{_firma_token(charge_id, llave)}"


def leer_token(token: str, llave: str) -> str:
    charge_id, _, firma = token.partition(".")
    if not charge_id or not firma or not hmac.compare_digest(firma, _firma_token(charge_id, llave)):
        raise FirmaInvalida("token inválido")
    return charge_id
