# Ya Quedó

[![Pruebas](https://github.com/yaquedo-mx/yaquedo/actions/workflows/pruebas.yml/badge.svg)](https://github.com/yaquedo-mx/yaquedo/actions/workflows/pruebas.yml)

Tu tienda de Shopify cobra con la app del banco de tu cliente (CoDi), sin comisión de tarjeta, y el pedido se marca como pagado solo. Nunca con una captura de pantalla.

**¿Eres revisor del Hackatón México?** Empieza en [Para revisores](#para-revisores): cómo probarlo en 3 minutos, el pago real que ya hicimos y dónde está cada requisito en el código.

Proyecto para el Shopify Bounty del Hackatón México. Usa la API de pey para generar cobros CoDi (QR y notificación push) y reacciona a sus webhooks firmados. No es un producto oficial de pey, de Banxico ni de Shopify.

## El problema

En México, una tienda en línea que cobra por transferencia vive con dos molestias. Primero, tiene que creerle a una captura de pantalla del cliente o revisar su banco a mano antes de surtir el pedido. Segundo, si cobra con tarjeta para evitarlo, paga comisión: con Shopify Payments en el plan Basic son 3.5% + $3.00 MXN por pedido ([shopify.com/mx/precios](https://www.shopify.com/mx/precios), 14-dic-2026).

CoDi resuelve las dos: el cliente paga desde la app de su banco, sin tarjeta, y según [Banco de México](https://www.banxico.org.mx/sistemas-de-pago/codi-cobro-digital-banco-me.html) las operaciones no generan comisiones adicionales; [pey](https://pey.mx/codi) tampoco cobra comisión por cobro hoy. Ya Quedó conecta eso con Shopify: el pedido se marca pagado solo cuando pey confirma el pago, en la tienda o en un cobro mandado por WhatsApp.

## Para revisores

### Pruébalo en 3 minutos

1. Abre la tienda de demo. La URL y la contraseña van en el formulario de la entrega.
2. Compra "Producto de prueba" ($0.01 MXN) y elige **"Paga desde la app de tu banco (CoDi)"**.
3. Después de comprar verás el QR. Escanéalo con CoDi en la app de tu banco, o escribe tu celular para que el cobro te llegue ahí.
4. Paga. Sin recargar, la página cambia a **"¡Pagado! Ya quedó."**

El pago es real ($0.01) y va a la cuenta de prueba que publica pey. Las instrucciones completas están en el formulario de la entrega.

### Ya lo probamos con dinero real

El 14 de diciembre de 2026 compramos el producto de prueba (pedido #1004, $0.01 MXN) y lo pagamos con CoDi desde la app de Banamex. En segundos, sin que nadie tocara nada:

- la página de "Gracias" mostró el QR y, al pagar, cambió sola a "¡Pago recibido! Ya quedó.";
- pey mandó `codi.qr.payment_received` y la firma se verificó;
- el pedido quedó **Pagado** en Shopify, con la etiqueta `codi-pagado` y la clave de rastreo en la nota (0859…4861).

| 1. Después de comprar | 2. En la app del banco | 3. Pago hecho | 4. La página cambia sola |
| --- | --- | --- | --- |
| ![QR en la página de Gracias](docs/1-gracias-qr.png) | ![Confirmación del cobro CoDi en la app del banco](docs/4-banco-confirmar.png) | ![Operación exitosa en la app del banco](docs/6-banco-exitosa.png) | ![Pago recibido en la página de Gracias](docs/2-gracias-pagado.png) |

Lo que ve la tienda, sin haber hecho nada:

![Pedido #1004 pagado en el admin de Shopify](docs/3-admin-pedido.png)

Las capturas tienen tapados el correo del cliente, la cuenta de origen, el número de autorización y parte de la clave de rastreo. La cuenta de destino es la cuenta de prueba que publica pey.

### Cinco cosas que hace Ya Quedó, y cómo comprobarlas

1. **Adiós a la captura falsa.** Un pedido solo se marca pagado cuando pey lo dice, nunca por un comprobante que mande el cliente. Además del aviso firmado de pey, antes de marcarlo le preguntamos a pey por esa misma transacción (`GET /transaction/{id}`): si no está pagada por el mismo monto, no se marca. El bloque del pedido en el admin dice cómo supimos del pago. Código: `confirmar_en_pey` en [`backend/handlers/pey_webhook.py`](backend/handlers/pey_webhook.py).
2. **Estado en vivo, con números reales.** `GET /estado` (y `/estado.json`) muestra en este momento cuántos pedidos se pagaron con CoDi, cuánto tarda del banco al pedido pagado y del QR al pago, cuántos pagos se confirmaron dos veces, cuántos se rescataron sin aviso y cuántos pagos dobles se detectaron. Sin datos de clientes, tiendas ni pedidos. Código: [`backend/yaquedo/metricas.py`](backend/yaquedo/metricas.py). La URL va en el formulario de la entrega.
3. **Cualquier tienda, cada una con su cuenta de pey.** Se instala con OAuth y cada tienda conecta su propia llave de pey: el dinero va directo a su cuenta. Hay dos tiendas de demostración de dos negocios distintos, una cafetería y una panadería (ver [Instalación en cada tienda](#instalación-en-cada-tienda)).
4. **Cobro rápido por WhatsApp, sin carrito.** Para quien vende por WhatsApp o Instagram: en la página de la app, la tienda escribe concepto y monto; creamos el pedido en Shopify (`orderCreate`) y su cobro CoDi, y le damos el link listo para WhatsApp, correo o SMS. Cuando el cliente paga, el pedido se marca solo. Código: `cobro_rapido` en [`backend/handlers/instalar.py`](backend/handlers/instalar.py).
5. **Cuánto se ahorró la tienda.** Cada pedido pagado dice cuánto habría costado con tarjeta, y el bloque suma el mes. Usamos la tarifa publicada de Shopify Payments para el plan Basic en México, 3.5% + $3.00 MXN por pedido con tarjeta en línea ([shopify.com/mx/precios](https://www.shopify.com/mx/precios), leída el 14-dic-2026; la página no dice si incluye IVA). Del lado de CoDi no hay comisión que restar: pey publica "Cero comisiones" en [pey.mx/codi](https://pey.mx/codi), sus [términos del API](https://pey.mx/legal/terminos-api) (13-oct-2026) dicen que el servicio es gratuito y que, si algún día cobra, avisará con 30 días y nunca será un porcentaje de los cobros. En nuestros pagos reales, la transacción de pey trae `applicationFee` vacío y ninguna comisión en `amountBreakdown`. Lo único que podría cobrar algo es el banco de la tienda por recibir transferencias. También va en el CSV de contabilidad.

### Dónde está cada requisito

| Requisito | Dónde |
| --- | --- |
| Todo con AWS CDK | [`infra/yaquedo_stack.py`](infra/yaquedo_stack.py): un stack, con pruebas en [`infra/tests/test_stack.py`](infra/tests/test_stack.py) |
| APIs con API Gateway + Lambda en Python | `HttpApi` con límite de 20 peticiones por segundo ([`infra/yaquedo_stack.py`](infra/yaquedo_stack.py)) y cuatro Lambdas en Python 3.12 en [`backend/handlers/`](backend/handlers/) |
| DynamoDB | Tres tablas: tiendas, cobros (con índice por pedido y por estado) y webhooks ya recibidos |
| Cobro CoDi con el API de pey | `POST /codi/qr` y `POST /codi/pn` en [`backend/yaquedo/pey.py`](backend/yaquedo/pey.py) |
| Reaccionar al resultado | Webhook de pey verificado con Standard Webhooks en [`backend/yaquedo/firmas.py`](backend/yaquedo/firmas.py), deduplicado por `webhook-id` y confirmado con `GET /transaction/{id}` antes de marcar el pedido ([`backend/handlers/pey_webhook.py`](backend/handlers/pey_webhook.py)) |
| Conciliación | Solo por ids y `externalMetadata`, nunca por el concepto: [`backend/yaquedo/conciliacion.py`](backend/yaquedo/conciliacion.py). Cubre pagado, duplicado, vencido, monto distinto y cobro desconocido |
| Efecto en Shopify | `orderMarkAsPaid`, etiqueta y nota en [`backend/yaquedo/shopify.py`](backend/yaquedo/shopify.py) |
| Interfaz para el cliente | Extensión de checkout en [`shopify-app/extensions/pago-banco/`](shopify-app/extensions/pago-banco/) |
| Pruebas | `make test` corre las del backend y las del stack |

### Cómo usamos el API de pey

| Llamada de pey | Para qué | Dónde |
| --- | --- | --- |
| `POST /codi/qr` | Crear el cobro con QR de cada pedido, y uno nuevo si vence (hasta 10 renovaciones) | [`backend/yaquedo/cargos.py`](backend/yaquedo/cargos.py) |
| `POST /codi/pn` | Mandar el cobro al celular del cliente (como mucho 3 por pedido, uno por minuto) | [`backend/yaquedo/cargos.py`](backend/yaquedo/cargos.py) |
| Webhooks `codi.qr.payment_received` y `codi.pn.payment_received` | Saber que el cliente pagó. Firma Standard Webhooks, deduplicados por `webhook-id` | [`backend/handlers/pey_webhook.py`](backend/handlers/pey_webhook.py) |
| `GET /transaction/{id}` | Confirmar cada aviso antes de marcar el pedido, y leer banco, últimos 4 dígitos y clave de rastreo de un pago doble para devolverlo | `confirmar_en_pey` en [`backend/handlers/pey_webhook.py`](backend/handlers/pey_webhook.py), [`backend/yaquedo/admin.py`](backend/yaquedo/admin.py) |
| `GET /transaction/codi/qr/{id}` | Mientras el cliente espera en la página, preguntar por sus QR si el aviso tarda (cada 20 s como mucho) | `del_cobro` en [`backend/yaquedo/rescate.py`](backend/yaquedo/rescate.py) |
| `GET /transaction/api-key` | El barrido de cada 5 minutos busca pagos cuyo aviso nunca llegó; también valida la llave de una tienda nueva sin mover dinero | `pagos_perdidos` en [`backend/yaquedo/rescate.py`](backend/yaquedo/rescate.py), [`backend/handlers/instalar.py`](backend/handlers/instalar.py) |

Cada cobro lleva en `metadata.externalMetadata` la tienda, el pedido y el id del cobro: así se concilia sin depender del concepto. No usamos `POST /bank-account` (no registramos CLABEs) ni los links de pago de pey, porque el link de Ya Quedó crea y marca un pedido de Shopify.

### Qué no hace (todavía)

- Se instala con OAuth en cualquier tienda de nuestra organización. Para tiendas de otras organizaciones falta la revisión del App Store de Shopify (ver [Instalación en cada tienda](#instalación-en-cada-tienda)).
- Si un cobro vence, pey no manda aviso. El barrido de cada 5 minutos primero le pregunta a pey si hubo un pago que no avisó; si no lo hubo, lo marca como vencido por la hora y el cliente puede pedir un QR nuevo. Si el pago llega después, el barrido igual lo encuentra.
- En la demo, el dinero va a la cuenta de prueba de pey, no a una tienda real.
- Nunca registra CLABEs (no llama a `POST /bank-account`) y nunca recibe ni guarda el dinero: va directo del banco del cliente a la cuenta de la tienda.

## Estructura

| Carpeta | Qué hay |
| --- | --- |
| `infra/` | AWS CDK en Python: un stack con API Gateway, Lambdas y DynamoDB |
| `backend/` | Lambdas en Python 3.12 y sus pruebas (`pytest`) |
| `shopify-app/` | App de Shopify (Shopify CLI) y extensión de la página de "Gracias" |
| `docs/` | Capturas de la prueba con dinero real del 14-dic-2026 |

## Reglas de seguridad

- Ninguna llave (pey, secreto del webhook, Shopify, AWS) va en el repo. Viven en SSM Parameter Store como `SecureString`.
- El código nunca llama a `POST /bank-account`: no registra CLABEs.

## Instalación en cada tienda

Ya Quedó se instala con el flujo OAuth de Shopify (authorization code grant):

1. La tienda abre la app: `GET /app?shop=<tienda>.myshopify.com` la manda a autorizar el permiso `write_orders`, con un `state` firmado que vence en 10 minutos y sirve una sola vez.
2. Shopify regresa a `GET /auth/callback`. Revisamos la firma HMAC de Shopify, el dominio de la tienda y el `state`, cambiamos el `code` por un token que vence en una hora (`expiring=1`) y lo guardamos con su refresh token en SSM (`/yaquedo/shops/<tienda>/shopify_token`). El token se renueva solo; cada renovación guarda el par nuevo.
3. La tienda llega a su página de alta (`/tienda/<sesión>`, firmada, 1 hora): pega su propia API key de pey y el secreto de su webhook. Validamos la llave con una consulta de solo lectura a pey antes de guardarla en SSM, y nunca la volvemos a mostrar. Ahí mismo ve la URL de su webhook: `/webhooks/pey/<tienda>`.
4. Al desinstalar (`app/uninstalled`) se borran de SSM el token de Shopify y las dos llaves de pey de esa tienda.

Cada tienda cobra con su propia cuenta de pey; el dinero nunca pasa por nosotros.

**Límite de Shopify, dicho tal cual:** para instalarla en tiendas de otras organizaciones, Shopify pide distribución pública (revisión del App Store) y, para apps personalizadas creadas desde el 20-nov-2026, una lista de IPs permitidas. Mientras tanto se puede instalar en las tiendas de desarrollo de nuestra organización, que es como la probamos.

## Cómo funciona

```mermaid
sequenceDiagram
    participant C as Cliente
    participant S as Shopify
    participant Y as Ya Quedó (AWS)
    participant P as pey
    participant B as Banco del cliente
    C->>S: Compra y elige "CoDi" en el checkout
    S->>Y: orders/create (HMAC)
    Y->>P: POST /codi/qr o /codi/pn
    P-->>Y: QR o cobro al celular
    Y-->>C: Página con el QR y cuenta regresiva
    C->>B: Escanea y confirma en su app
    B->>P: Transferencia CoDi
    P->>Y: codi.qr.payment_received (firmado)
    Y->>P: GET /transaction/{id}: ¿pagado por el mismo monto?
    P-->>Y: PAID
    Y->>S: orderMarkAsPaid + etiqueta + clave de rastreo
    Y-->>C: "Ya quedó"
```

En el cobro rápido por WhatsApp, los dos primeros pasos cambian: la tienda escribe concepto y monto, Ya Quedó crea el pedido con `orderCreate` y su cobro, y el cliente abre el link. De ahí en adelante es igual.

1. El cliente elige "Paga desde la app de tu banco (CoDi)" en el checkout.
2. Shopify manda `orders/create` a `/webhooks/shopify` (HMAC verificado). Si el método de pago es el nuestro, se crea un cobro CoDi en pey (`POST /codi/qr`) y su token firmado se guarda en el pedido.
3. La extensión muestra el QR y, en el celular, un campo para recibir el cobro por push (`POST /codi/pn`).
4. pey manda `codi.qr.payment_received` o `codi.pn.payment_received` a `/webhooks/pey/<tienda>`. Se verifica con Standard Webhooks y se deduplica por `webhook-id`.
5. Se concilia por ids y `externalMetadata` (nunca por el concepto) y se llama a `orderMarkAsPaid`, con la etiqueta `codi-pagado` y la clave de rastreo en la nota.
6. Un barrido cada 5 minutos le pregunta a pey por pagos cuyo aviso no llegó (`GET /transaction/api-key`) y los procesa igual que un aviso. Después marca los cobros vencidos (pey no avisa cuando un cobro vence) y reintenta lo que Shopify no aceptó.

## Desplegar

Requisitos: Python 3.12, Node 20+, AWS CLI con credenciales, AWS CDK.

    make setup
    make test
    make deploy REGION=<tu-región>

La salida `ApiUrl` es la base de todas las URLs. Después:

1. Guarda los secretos en SSM (`SecureString`):
   - `/yaquedo/app/token_key` (aleatorio, `openssl rand -hex 32`)
   - `/yaquedo/app/shopify_api_secret`
   - `/yaquedo/app/shopify_client_id`
2. En `shopify-app/shopify.app.toml` pon tu `client_id` y `<ApiUrl>`, y corre `shopify app deploy`.
3. Instala la app en la tienda (abre `<ApiUrl>/app?shop=<tienda>.myshopify.com`). Al terminar llegas a la página de alta: pega tu API key de pey y el secreto del webhook, y en el portal de pey apunta el webhook a la URL que te muestra (`<ApiUrl>/webhooks/pey/<tienda>`).
4. En el editor del checkout, agrega el bloque "Pago desde la app de tu banco" en "Gracias" y en "Estado del pedido", con la URL de la API.
5. Crea el método de pago manual "Paga desde la app de tu banco (CoDi)".

## Qué es real y qué no

- Los cobros son reales y van al ambiente productivo de pey. En la demo, el dinero va a la cuenta de prueba que publica pey.
- Probado el 14-dic-2026 con un pago real de $0.01 desde la app de Banamex.
- Hallazgos sobre la API que publicaron otros participantes del hackatón (no todos los comprobamos nosotros) y cómo los manejamos:
  - Un cobro sin `numRef` lo rechaza el banco: siempre lo mandamos.
  - Un cobro vencido no manda evento: lo cubre el barrido.
  - El concepto se sanea: no conciliamos por texto.
  - `metadata.clabe` es de quien paga: no la usamos para conciliar.
- El código nunca llama a `POST /bank-account`.
- Ya Quedó nunca recibe ni guarda el dinero: va directo de la cuenta del cliente a la de la tienda.
