from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integ
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

SSM_PREFIX = "/yaquedo"


class YaQuedoStack(Stack):
    def __init__(self, scope: Construct, id: str, *, codigo: str, **kwargs) -> None:
        super().__init__(scope, id, **kwargs)

        shops = ddb.TableV2(
            self, "Shops", table_name="yaquedo-shops",
            partition_key=ddb.Attribute(name="shopId", type=ddb.AttributeType.STRING),
            removal_policy=RemovalPolicy.DESTROY,
        )
        charges = ddb.TableV2(
            self, "Charges", table_name="yaquedo-charges",
            partition_key=ddb.Attribute(name="chargeId", type=ddb.AttributeType.STRING),
            global_secondary_indexes=[
                ddb.GlobalSecondaryIndexPropsV2(
                    index_name="porPedido",
                    partition_key=ddb.Attribute(name="shopOrder", type=ddb.AttributeType.STRING),
                ),
                ddb.GlobalSecondaryIndexPropsV2(
                    index_name="porEstado",
                    partition_key=ddb.Attribute(name="status", type=ddb.AttributeType.STRING),
                    sort_key=ddb.Attribute(name="expiresAt", type=ddb.AttributeType.NUMBER),
                ),
            ],
            removal_policy=RemovalPolicy.DESTROY,
        )
        eventos = ddb.TableV2(
            self, "WebhookEvents", table_name="yaquedo-webhook-events",
            partition_key=ddb.Attribute(name="webhookId", type=ddb.AttributeType.STRING),
            time_to_live_attribute="ttl",
            removal_policy=RemovalPolicy.DESTROY,
        )

        entorno = {
            "TABLA_SHOPS": shops.table_name,
            "TABLA_CHARGES": charges.table_name,
            "TABLA_EVENTOS": eventos.table_name,
            "SSM_PREFIX": SSM_PREFIX,
            "METODO_PAGO": "codi",
            # Plazo de pago: a las N horas sin pago el pedido se etiqueta codi-sin-pago.
            # Cancelarlo y regresar el inventario es opcional y va apagado: cdk deploy -c cancelarSinPago=true
            "PLAZO_PAGO_HORAS": str(self.node.try_get_context("plazoPagoHoras") or 48),
            "CANCELAR_SIN_PAGO": "true" if str(self.node.try_get_context("cancelarSinPago")).lower() == "true"
            else "false",
        }
        leer_secretos = iam.PolicyStatement(
            actions=["ssm:GetParameter"],
            resources=[f"arn:{self.partition}:ssm:{self.region}:{self.account}:parameter{SSM_PREFIX}/*"],
        )
        # El token de admin de Shopify dura 24 h: las Lambdas lo renuevan y solo pueden sobrescribir ese parámetro.
        # Con la instalación por OAuth también guardan la llave de pey que pega cada tienda, y las borran al desinstalar.
        renovar_token_shopify = iam.PolicyStatement(
            actions=["ssm:PutParameter", "ssm:DeleteParameter"],
            resources=[
                f"arn:{self.partition}:ssm:{self.region}:{self.account}:parameter{SSM_PREFIX}/shops/*/{p}"
                for p in ("shopify_token", "pey_api_key", "pey_webhook_secret")
            ],
        )
        asset = lambda_.Code.from_asset(codigo)

        def funcion(nombre: str, handler: str, timeout: int = 20) -> lambda_.Function:
            log = logs.LogGroup(
                self, f"{nombre}Logs", log_group_name=f"/aws/lambda/yaquedo-{nombre}",
                retention=logs.RetentionDays.ONE_MONTH, removal_policy=RemovalPolicy.DESTROY,
            )
            fn = lambda_.Function(
                self, nombre, function_name=f"yaquedo-{nombre}",
                runtime=lambda_.Runtime.PYTHON_3_12, architecture=lambda_.Architecture.ARM_64,
                handler=handler, code=asset, memory_size=256, timeout=Duration.seconds(timeout),
                environment=entorno, log_group=log,
            )
            fn.add_to_role_policy(leer_secretos)
            fn.add_to_role_policy(renovar_token_shopify)
            for tabla in (shops, charges, eventos):
                tabla.grant_read_write_data(fn)
            return fn

        pey_webhook = funcion("pey-webhook", "handlers.pey_webhook.handler")
        shopify_webhooks = funcion("shopify-webhooks", "handlers.shopify_webhooks.handler")
        pay_api = funcion("pay-api", "handlers.pay_api.handler")
        sweeper = funcion("sweeper", "handlers.sweeper.handler", timeout=120)

        api = apigw.HttpApi(
            self, "Api", api_name="yaquedo",
            create_default_stage=False,
            cors_preflight=apigw.CorsPreflightOptions(
                allow_origins=["*"],
                allow_methods=[apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST],
                allow_headers=["content-type", "authorization"],
                max_age=Duration.hours(1),
            ),
        )
        apigw.HttpStage(
            self, "Default", http_api=api, stage_name="$default", auto_deploy=True,
            throttle=apigw.ThrottleSettings(rate_limit=20, burst_limit=40),
        )

        def ruta(path: str, metodo: apigw.HttpMethod, fn: lambda_.Function, nombre: str) -> None:
            api.add_routes(
                path=path, methods=[metodo],
                integration=integ.HttpLambdaIntegration(f"{nombre}Int", fn),
            )

        ruta("/webhooks/pey/{shopId}", apigw.HttpMethod.POST, pey_webhook, "PeyWebhook")
        ruta("/webhooks/shopify", apigw.HttpMethod.POST, shopify_webhooks, "ShopifyWebhooks")
        ruta("/charges/{token}", apigw.HttpMethod.GET, pay_api, "ChargeGet")
        ruta("/charges/{token}/push", apigw.HttpMethod.POST, pay_api, "ChargePush")
        ruta("/charges/{token}/renew", apigw.HttpMethod.POST, pay_api, "ChargeRenew")
        ruta("/charges/por-pedido/{orderGid}", apigw.HttpMethod.GET, pay_api, "ChargePorPedido")
        ruta("/pagar/{token}", apigw.HttpMethod.GET, pay_api, "Pagar")
        ruta("/pagar/por-pedido/{orderGid}", apigw.HttpMethod.GET, pay_api, "PagarPorPedido")
        ruta("/privacidad", apigw.HttpMethod.GET, pay_api, "Privacidad")
        # Bloque del pedido en el admin de Shopify (autenticado con el ID token de Shopify).
        ruta("/admin/orders/{orderId}", apigw.HttpMethod.GET, pay_api, "AdminPedido")
        ruta("/admin/orders/{orderId}/verify", apigw.HttpMethod.POST, pay_api, "AdminVerificar")
        ruta("/admin/export", apigw.HttpMethod.POST, pay_api, "AdminExportar")
        # Instalación en cualquier tienda (OAuth) y alta de la llave de pey.
        ruta("/app", apigw.HttpMethod.GET, pay_api, "App")
        ruta("/auth/callback", apigw.HttpMethod.GET, pay_api, "AuthCallback")
        ruta("/tienda/{sesion}", apigw.HttpMethod.GET, pay_api, "TiendaVer")
        ruta("/tienda/{sesion}", apigw.HttpMethod.POST, pay_api, "TiendaGuardar")
        ruta("/estado", apigw.HttpMethod.GET, pay_api, "Estado")
        ruta("/estado.json", apigw.HttpMethod.GET, pay_api, "EstadoJson")
        ruta("/admin/export/{firma}", apigw.HttpMethod.GET, pay_api, "AdminCsv")

        events.Rule(
            self, "Barrido", schedule=events.Schedule.rate(Duration.minutes(5)),
            targets=[targets.LambdaFunction(sweeper)],
        )

        CfnOutput(self, "ApiUrl", value=api.api_endpoint)
        CfnOutput(self, "WebhookPeyUrl", value=f"{api.api_endpoint}/webhooks/pey/<shopId>")
        CfnOutput(self, "WebhookShopifyUrl", value=f"{api.api_endpoint}/webhooks/shopify")
