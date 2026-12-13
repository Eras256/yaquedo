import base64
import os

import boto3
import pytest
from moto import mock_aws

SECRETO_PEY = "whsec_" + base64.b64encode(b"secreto-de-prueba-32-bytes-aaaaa").decode()
SECRETO_SHOPIFY = "shpss_prueba"


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "mx-central-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("TABLA_SHOPS", "shops")
    monkeypatch.setenv("TABLA_CHARGES", "charges")
    monkeypatch.setenv("TABLA_EVENTOS", "webhook_events")
    from yaquedo import secretos

    secretos._cache.clear()
    with mock_aws():
        ddb = boto3.client("dynamodb")
        ddb.create_table(
            TableName="shops", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "shopId", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "shopId", "AttributeType": "S"}],
        )
        ddb.create_table(
            TableName="webhook_events", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "webhookId", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "webhookId", "AttributeType": "S"}],
        )
        ddb.create_table(
            TableName="charges", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "chargeId", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "chargeId", "AttributeType": "S"},
                {"AttributeName": "shopOrder", "AttributeType": "S"},
                {"AttributeName": "status", "AttributeType": "S"},
                {"AttributeName": "expiresAt", "AttributeType": "N"},
            ],
            GlobalSecondaryIndexes=[
                {"IndexName": "porPedido", "KeySchema": [{"AttributeName": "shopOrder", "KeyType": "HASH"}],
                 "Projection": {"ProjectionType": "ALL"}},
                {"IndexName": "porEstado", "KeySchema": [
                    {"AttributeName": "status", "KeyType": "HASH"},
                    {"AttributeName": "expiresAt", "KeyType": "RANGE"}],
                 "Projection": {"ProjectionType": "ALL"}},
            ],
        )
        ssm = boto3.client("ssm")
        for nombre, valor in {
            "/yaquedo/shops/demo/pey_webhook_secret": SECRETO_PEY,
            "/yaquedo/shops/demo/pey_api_key": "pey_llave_falsa",
            "/yaquedo/shops/demo/shopify_token": "shpat_falso",
            "/yaquedo/app/shopify_api_secret": SECRETO_SHOPIFY,
            "/yaquedo/app/token_key": "llave-de-tokens",
        }.items():
            ssm.put_parameter(Name=nombre, Value=valor, Type="SecureString")
        boto3.resource("dynamodb").Table("shops").put_item(Item={"shopId": "demo", "dominio": "demo.myshopify.com"})
        yield
