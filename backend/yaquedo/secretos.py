"""Secretos en SSM Parameter Store (SecureString). Nunca se registran en logs."""

import os

import boto3
from botocore.exceptions import ClientError

_cache: dict[str, str | None] = {}


def _prefijo() -> str:
    return os.environ.get("SSM_PREFIX", "/yaquedo")


def obtener(ruta: str) -> str | None:
    nombre = f"{_prefijo()}/{ruta}"
    if nombre not in _cache:
        try:
            r = boto3.client("ssm").get_parameter(Name=nombre, WithDecryption=True)
            _cache[nombre] = r["Parameter"]["Value"]
        except ClientError as e:
            if e.response["Error"]["Code"] != "ParameterNotFound":
                raise
            _cache[nombre] = None
    return _cache[nombre]


def pey_api_key(shop: str) -> str | None:
    return obtener(f"shops/{shop}/pey_api_key")


def pey_webhook_secret(shop: str) -> str | None:
    return obtener(f"shops/{shop}/pey_webhook_secret")


def shopify_token(shop: str) -> str | None:
    return obtener(f"shops/{shop}/shopify_token")


def shopify_api_secret() -> str | None:
    return obtener("app/shopify_api_secret")


def llave_tokens() -> str:
    llave = obtener("app/token_key")
    if not llave:
        raise RuntimeError("falta el parámetro app/token_key en SSM")
    return llave
