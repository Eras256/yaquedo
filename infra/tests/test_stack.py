import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from yaquedo_stack import YaQuedoStack


def _plantilla(tmp_path) -> Template:
    (tmp_path / "handlers").mkdir()
    app = cdk.App()
    stack = YaQuedoStack(app, "Prueba", codigo=str(tmp_path), env=cdk.Environment(account="123456789012", region="mx-central-1"))
    return Template.from_stack(stack)


def test_tres_tablas_con_gsi_y_ttl(tmp_path):
    t = _plantilla(tmp_path)
    t.resource_count_is("AWS::DynamoDB::GlobalTable", 3)
    t.has_resource_properties("AWS::DynamoDB::GlobalTable", {
        "TableName": "yaquedo-charges",
        "GlobalSecondaryIndexes": Match.array_with([Match.object_like({"IndexName": "porPedido"}),
                                                    Match.object_like({"IndexName": "porEstado"})]),
    })
    t.has_resource_properties("AWS::DynamoDB::GlobalTable", {
        "TableName": "yaquedo-webhook-events",
        "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True},
    })


def test_lambdas_python_312_con_logs_de_30_dias(tmp_path):
    t = _plantilla(tmp_path)
    t.resource_count_is("AWS::Lambda::Function", 4)
    t.all_resources_properties("AWS::Lambda::Function", {"Runtime": "python3.12"})
    t.all_resources_properties("AWS::Logs::LogGroup", {"RetentionInDays": 30})


def test_api_con_throttling_y_rutas(tmp_path):
    t = _plantilla(tmp_path)
    t.has_resource_properties("AWS::ApiGatewayV2::Stage", {
        "DefaultRouteSettings": {"ThrottlingRateLimit": 20, "ThrottlingBurstLimit": 40},
    })
    for ruta in ("POST /webhooks/pey/{shopId}", "POST /webhooks/shopify", "GET /charges/{token}",
                 "POST /charges/{token}/push", "POST /charges/{token}/renew", "GET /pagar/{token}",
                 "GET /charges/por-pedido/{orderGid}", "GET /pagar/por-pedido/{orderGid}",
                 "GET /admin/orders/{orderId}", "POST /admin/orders/{orderId}/verify",
                 "POST /admin/export", "GET /admin/export/{firma}", "GET /app", "GET /auth/callback",
                 "GET /tienda/{sesion}", "POST /tienda/{sesion}", "GET /estado", "GET /estado.json"):
        t.has_resource_properties("AWS::ApiGatewayV2::Route", {"RouteKey": ruta})


def test_barrido_cada_5_minutos(tmp_path):
    _plantilla(tmp_path).has_resource_properties("AWS::Events::Rule", {"ScheduleExpression": "rate(5 minutes)"})


def test_secretos_solo_por_ssm_y_sin_llaves_en_el_entorno(tmp_path):
    t = _plantilla(tmp_path)
    t.has_resource_properties("AWS::IAM::Policy", {"PolicyDocument": {"Statement": Match.array_with([
        Match.object_like({"Action": "ssm:GetParameter"})])}})
    for fn in t.find_resources("AWS::Lambda::Function").values():
        variables = fn["Properties"]["Environment"]["Variables"]
        assert not any(("KEY" in k or "SECRET" in k or "TOKEN" in k) for k in variables)


def test_solo_escribe_los_secretos_de_cada_tienda_nunca_los_de_la_app(tmp_path):
    t = _plantilla(tmp_path)
    vistos = 0
    for politica in t.find_resources("AWS::IAM::Policy").values():
        for st in politica["Properties"]["PolicyDocument"]["Statement"]:
            acciones = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
            if {"ssm:PutParameter", "ssm:DeleteParameter"} & set(acciones):
                vistos += 1
                recursos = str(st["Resource"])
                assert "/app/" not in recursos
                for p in ("shops/*/shopify_token", "shops/*/pey_api_key", "shops/*/pey_webhook_secret"):
                    assert p in recursos
    assert vistos
