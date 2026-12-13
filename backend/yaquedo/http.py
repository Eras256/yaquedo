import base64
import json


def cuerpo_crudo(event: dict) -> bytes:
    cuerpo = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(cuerpo)
    return cuerpo.encode()


def headers(event: dict) -> dict:
    return {k.lower(): v for k, v in (event.get("headers") or {}).items()}


def respuesta(status: int, cuerpo: dict | None = None) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(cuerpo or {}, default=str),
    }


def html(status: int, contenido: str) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
        "body": contenido,
    }
