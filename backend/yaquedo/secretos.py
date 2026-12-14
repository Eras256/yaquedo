"""Secretos en SSM Parameter Store (SecureString). Nunca se registran en logs."""

import os

import boto3
from botocore.exceptions import ClientError

_cache: dict[str, str] = {}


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
            return None
    return _cache[nombre]


def guardar(ruta: str, valor: str) -> None:
    """Sobrescribe un SecureString y actualiza la caché de esta Lambda."""
    nombre = f"{_prefijo()}/{ruta}"
    boto3.client("ssm").put_parameter(Name=nombre, Value=valor, Type="SecureString", Overwrite=True)
    _cache[nombre] = valor


def borrar(ruta: str) -> None:
    nombre = f"{_prefijo()}/{ruta}"
    try:
        boto3.client("ssm").delete_parameter(Name=nombre)
    except ClientError as e:
        if e.response["Error"]["Code"] != "ParameterNotFound":
            raise
    _cache.pop(nombre, None)


def pey_api_key(shop: str) -> str | None:
    return obtener(f"shops/{shop}/pey_api_key")


def pey_webhook_secret(shop: str) -> str | None:
    return obtener(f"shops/{shop}/pey_webhook_secret")


def shopify_api_secret() -> str | None:
    return obtener("app/shopify_api_secret")


def shopify_client_id() -> str | None:
    return obtener("app/shopify_client_id")


def llave_tokens() -> str:
    llave = obtener("app/token_key")
    if not llave:
        raise RuntimeError("falta el parámetro app/token_key en SSM")
    return llave
