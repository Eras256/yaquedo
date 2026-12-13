# Ya Quedó

Tu tienda de Shopify cobra con la app del banco de tu cliente (CoDi), sin comisión, y el pedido se marca como pagado solo.

Proyecto para el Shopify Bounty del Hackatón México. Usa la API de pey para generar cobros CoDi (QR y notificación push) y reacciona a sus webhooks firmados. No es un producto oficial de pey, de Banxico ni de Shopify.

## Estructura

| Carpeta | Qué hay |
| --- | --- |
| `infra/` | AWS CDK en Python: un stack con API Gateway, Lambdas y DynamoDB |
| `backend/` | Lambdas en Python 3.12 y sus pruebas (`pytest`) |
| `shopify-app/` | App de Shopify (Shopify CLI) y extensión de la página de "Gracias" |
| `docs/` | Diagrama, instrucciones de prueba y declaración de componentes |

## Reglas de seguridad

- Ninguna llave (pey, secreto del webhook, Shopify, AWS) va en el repo. Viven en SSM Parameter Store como `SecureString`.
- El código nunca llama a `POST /bank-account`: no registra CLABEs.

## Una sola tienda (y cómo sería para varias)

Para el hackatón, Ya Quedó se instala como **app personalizada en una sola tienda**: no se publica en el App Store, porque Shopify no permite ahí apps que cobren fuera de su checkout. El token de admin de la tienda (`write_orders`) se guarda a mano en SSM (`/yaquedo/shops/<tienda>/shopify_token`).

Para varias tiendas, se agregaría una Lambda `shopify_auth` con el flujo OAuth de Shopify y un `state` contra CSRF. Al instalar, guardaría el token de cada tienda en SSM y su registro en la tabla `shops`. El resto ya funciona por tienda: cada una tiene su API key de pey, su secreto de webhook y su URL `/webhooks/pey/<tienda>`.

Instrucciones de despliegue y prueba: en construcción.
