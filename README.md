# Ya Quedó

[![Pruebas](https://github.com/yaquedo-mx/yaquedo/actions/workflows/pruebas.yml/badge.svg)](https://github.com/yaquedo-mx/yaquedo/actions/workflows/pruebas.yml)

Tu tienda de Shopify cobra con la app del banco de tu cliente (CoDi), sin comisión de tarjeta, y el pedido se marca como pagado solo. Nunca con una captura de pantalla.

| Míralo | Enlace |
| --- | --- |
| **Página del proyecto**, con un demo que no pide cuenta | [yaquedo-mx.github.io/yaquedo](https://yaquedo-mx.github.io/yaquedo/) |
| **Tienda 1: La Esquina**, cafetería | [yaquedo-demo.myshopify.com](https://yaquedo-demo.myshopify.com) |
| **Tienda 2: Horno de Barrio**, panadería | [yaquedo-prueba-instalar.myshopify.com](https://yaquedo-prueba-instalar.myshopify.com) |

Shopify les pone contraseña a las tiendas de desarrollo. La de cada una va en el formulario de la entrega.

**¿Eres revisor del Hackatón México?** Empieza en [Para revisores](#para-revisores): cómo probarlo en 3 minutos, los pagos reales que ya hicimos y dónde está cada requisito en el código.

**En corto:**

- **Se instala con OAuth de Shopify.** La tienda abre la app, autoriza un solo permiso (`write_orders`) y pega su propia llave de pey. Nadie edita código ni comparte contraseñas.
- **El cliente paga como le acomode.** Escribe su celular y el cobro le llega a la app de su banco, o escanea el QR.
- **El pedido se marca pagado solo**, después de verificar la firma del aviso de pey y de preguntarle a pey por esa transacción.
- **El dinero nunca pasa por nosotros:** va directo del banco del cliente a la cuenta de la tienda.
- **Todo corre en AWS con CDK:** API Gateway, Lambdas en Python y DynamoDB.

Proyecto para el Shopify Bounty del Hackatón México. Usa la API de pey para generar cobros CoDi (QR y notificación push) y reacciona a sus webhooks firmados. No es un producto oficial de pey, de Banxico ni de Shopify.

## El problema

En México, una tienda en línea que cobra por transferencia vive con dos molestias. Primero, tiene que creerle a una captura de pantalla del cliente o revisar su banco a mano antes de surtir el pedido. Segundo, si cobra con tarjeta para evitarlo, paga comisión: con Shopify Payments en el plan Basic son 3.5% + $3.00 MXN por pedido ([shopify.com/mx/precios](https://www.shopify.com/mx/precios), 14-dic-2026).

CoDi resuelve las dos: el cliente paga desde la app de su banco, sin tarjeta, y según [Banco de México](https://www.banxico.org.mx/sistemas-de-pago/codi-cobro-digital-banco-me.html) las operaciones no generan comisiones adicionales; [pey](https://pey.mx/codi) tampoco cobra comisión por cobro hoy. Ya Quedó conecta eso con Shopify: el pedido se marca pagado solo cuando pey confirma el pago, en la tienda o en un cobro mandado por WhatsApp.

## Para revisores

### Pruébalo en 3 minutos

1. Abre [La Esquina](https://yaquedo-demo.myshopify.com) u [Horno de Barrio](https://yaquedo-prueba-instalar.myshopify.com). La contraseña va en el formulario de la entrega.
2. Compra un producto de $0.01 MXN y elige **"Paga desde la app de tu banco (CoDi)"**.
3. Después de comprar, escribe tu celular y el cobro te llega a la app de tu banco. Si prefieres, escanea el QR que está debajo. Necesitas tener CoDi activado en tu banco.
4. Paga. Sin recargar, la página cambia a **"¡Pagado! Ya quedó."**

El pago es real ($0.01) y va a la cuenta de prueba que publica pey. Las instrucciones completas están en el formulario de la entrega.

¿No quieres pagar? La [página del proyecto](https://yaquedo-mx.github.io/yaquedo/#pruebalo) tiene un demo simulado que se usa sin cuenta y sin banco.

### Ya lo probamos con dinero real

El 14 de diciembre de 2026 compramos el producto de prueba (pedido #1004, $0.01 MXN) y lo pagamos con CoDi desde la app de Banamex. En segundos, sin que nadie tocara nada:

- la página de "Gracias" mostró el QR y, al pagar, cambió sola a "¡Pago recibido! Ya quedó.";
- pey mandó `codi.qr.payment_received` y la firma se verificó;
- el pedido quedó **Pagado** en Shopify, con la etiqueta `codi-pagado` y la clave de rastreo en la nota (0859…4861).

| 1. Después de comprar | 2. En la app del banco | 3. Pago hecho | 4. La página cambia sola |
| --- | --- | --- | --- |
| <img src="docs/1-gracias-qr.png" width="210" alt="QR en la página de Gracias"> | <img src="docs/4-banco-confirmar.png" width="210" alt="Confirmación del cobro CoDi en la app del banco"> | <img src="docs/6-banco-exitosa.png" width="210" alt="Operación exitosa en la app del banco"> | <img src="docs/2-gracias-pagado.png" width="210" alt="Pago recibido en la página de Gracias"> |

Lo que ve la tienda, sin haber hecho nada:

<img src="docs/3-admin-pedido.png" width="520" alt="Pedido #1004 pagado en el admin de Shopify">

#### Y el cobro directo al celular, en otra tienda

El 15 de diciembre instalamos la app con OAuth en la segunda tienda, una panadería, con otra llave de pey. Compramos unas conchas (pedido #1002, $0.01 MXN), escribimos el celular y el cobro llegó a la app de Banamex, sin escanear nada:

- pey mandó `codi.pn.payment_received`, verificamos la firma y le volvimos a preguntar a pey por la transacción antes de marcar el pedido;
- desde que el banco registró el pago hasta que el pedido quedó **Pagado** pasaron 4 segundos (clave de rastreo 0859…4960).

| 1. El cliente escribe su celular | 2. El cobro le llega a su banco | 3. Pago hecho |
| --- | --- | --- |
| <img src="docs/7-panaderia-celular.png" width="300" alt="Página de Gracias de la panadería con el QR y el botón Mandar el cobro a mi celular"> | <img src="docs/8-celular-confirmar.png" width="220" alt="Cobro del pedido 1002 en la app del banco"> | <img src="docs/9-celular-exitosa.png" width="220" alt="Operación exitosa en la app del banco"> |

La primera captura es de ese día, antes de poner el celular arriba del QR; hoy el campo del celular aparece primero.

Así quedó el pedido en el admin de la panadería, sin que nadie lo tocara:

<img src="docs/10-admin-celular.png" width="620" alt="Pedido #1002 pagado en el admin de Shopify">

En las capturas tapamos o recortamos los datos del cliente, la cuenta de origen, el beneficiario, el número de autorización y parte de la clave de rastreo. La cuenta de destino, en las dos tiendas, es la cuenta de prueba que publica pey.

#### Y el cobro por WhatsApp, sin carrito

El 15 de diciembre, a las 23:54, la panadería creó un cobro rápido de $0.01 MXN desde la página de la app (pedido #1006) y lo pagamos con CoDi desde el link. Le preguntamos a pey por la transacción y el pedido quedó **Pagado** 3 segundos después de que el banco registró el pago.

| 1. El link del cobro | 2. La página cambia sola |
| --- | --- |
| <img src="docs/11-whatsapp-cobro.png" width="260" alt="Página de pago del pedido 1006"> | <img src="docs/12-whatsapp-pagado.png" width="260" alt="Pedido 1006 pagado"> |

### Cinco cosas que hace Ya Quedó, y cómo comprobarlas

1. **Adiós a la captura falsa.** Un pedido solo se marca pagado cuando pey lo dice, nunca por un comprobante que mande el cliente. Además del aviso firmado de pey, antes de marcarlo le preguntamos a pey por esa misma transacción (`GET /transaction/{id}`): si no está pagada por el mismo monto, no se marca. El bloque del pedido en el admin dice cómo supimos del pago. Código: `confirmar_en_pey` en [`backend/handlers/pey_webhook.py`](backend/handlers/pey_webhook.py).
2. **Estado en vivo, con números reales.** `GET /estado` (y `/estado.json`) muestra en este momento cuántos pedidos se pagaron con CoDi, cuánto tarda del banco al pedido pagado y del QR al pago, cuántos pagos se confirmaron dos veces, cuántos se rescataron sin aviso y cuántos pagos dobles se detectaron. Sin datos de clientes, tiendas ni pedidos. Código: [`backend/yaquedo/metricas.py`](backend/yaquedo/metricas.py). La URL va en el formulario de la entrega.
3. **Cualquier tienda, cada una con su llave de pey.** Se instala con OAuth y cada tienda conecta su propia llave: el dinero va directo a la cuenta de esa llave. Hay dos tiendas de demostración, [La Esquina](https://yaquedo-demo.myshopify.com) (cafetería) y [Horno de Barrio](https://yaquedo-prueba-instalar.myshopify.com) (panadería). Cada una tiene su llave, y las dos depositan en la cuenta de prueba que publica pey (ver [Instalación en cada tienda](#instalación-en-cada-tienda)).
4. **Cobro rápido por WhatsApp, sin carrito.** Para quien vende por WhatsApp o Instagram: en la página de la app, la tienda escribe concepto y monto; creamos el pedido en Shopify (`orderCreate`) y su cobro CoDi, y le damos el link listo para WhatsApp, correo o SMS. Cuando el cliente paga, el pedido se marca solo. Código: `cobro_rapido` en [`backend/handlers/instalar.py`](backend/handlers/instalar.py).
5. **Cuánto se ahorró la tienda.** Cada pedido pagado dice cuánto habría costado con tarjeta, y el bloque suma el mes. Usamos la tarifa publicada de Shopify Payments para el plan Basic en México, 3.5% + $3.00 MXN por pedido con tarjeta en línea ([shopify.com/mx/precios](https://www.shopify.com/mx/precios), leída el 14-dic-2026; la página no dice si incluye IVA). Del lado de CoDi no hay comisión que restar: pey publica "Cero comisiones" en [pey.mx/codi](https://pey.mx/codi), sus [términos del API](https://pey.mx/legal/terminos-api) (13-oct-2026) dicen que el servicio es gratuito y que, si algún día cobra, avisará con 30 días y nunca será un porcentaje de los cobros. En nuestros pagos reales, la transacción de pey trae `applicationFee` vacío y ninguna comisión en `amountBreakdown`. Lo único que podría cobrar algo es el banco de la tienda por recibir transferencias. También va en el CSV de contabilidad.

### Lo demás que cubre

- **Lista de cobros:** en la página de la app, la tienda ve cuánto ha cobrado, cuántos pedidos están pagados, en espera o por revisar, y sus 20 cobros más recientes. Sin datos del cliente. Código: `lista_de_cobros` en [`backend/handlers/instalar.py`](backend/handlers/instalar.py).
- **Pedido cancelado:** si la tienda cancela el pedido (`orders/cancelled`), el cobro se cierra. Un pago que llegue después se etiqueta `codi-pago-pedido-cancelado` para devolverlo.
- **Plazo de pago:** a las 48 horas sin pago, el pedido se etiqueta `codi-sin-pago`. Cancelarlo y regresar el inventario es opcional y viene apagado (ver [Desplegar](#desplegar)).
- **Privacidad:** el celular del cobro push no se guarda. Hay aviso de privacidad en `/privacidad`, y se atienden `customers/data_request`, `customers/redact` y `shop/redact`.
- **CSV de contabilidad:** desde el bloque del pedido, con cada pago CoDi de la tienda, cómo supimos de él y la comisión de tarjeta que no se pagó.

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
| `shopify-app/` | App de Shopify (Shopify CLI) con dos extensiones: `pago-banco` (QR y cobro al celular en "Gracias" y en "Estado del pedido") y `bloque-pedido` (bloque del pedido en el admin) |
| `docs/` | Página del proyecto y capturas de los pagos reales del 14 y 15-dic-2026 |
| `.github/workflows/` | Pruebas del backend y del stack en cada PR |

Rutas de la API, todas en [`infra/yaquedo_stack.py`](infra/yaquedo_stack.py):

| Ruta | Para qué |
| --- | --- |
| `POST /webhooks/shopify` | `orders/create`, `orders/cancelled`, `app/uninstalled` y los tres webhooks de privacidad de Shopify (HMAC) |
| `POST /webhooks/pey/{tienda}` | Avisos de pago de pey (Standard Webhooks) |
| `GET /charges/...`, `POST /charges/{token}/push` y `/renew` | Lo que usa la extensión de checkout: estado del cobro, cobro al celular, QR nuevo |
| `GET /pagar/{token}` | Página de pago para abrir fuera de Shopify (el link del cobro rápido) |
| `GET /app`, `GET /auth/callback`, `/tienda/{sesión}` | Instalación con OAuth, alta de la llave de pey, cobro rápido y lista de cobros |
| `/admin/...` | Bloque del pedido en el admin (con el ID token de Shopify) y CSV de contabilidad |
| `GET /estado`, `GET /estado.json` | Estado en vivo, sin datos de clientes |
| `GET /privacidad` | Aviso de privacidad |

## Reglas de seguridad

- Ninguna llave (pey, secreto del webhook, Shopify, AWS) va en el repo. Viven en SSM Parameter Store como `SecureString`.
- El código nunca llama a `POST /bank-account`: no registra CLABEs.
- Las Lambdas solo leen parámetros bajo `/yaquedo/`, y solo pueden escribir o borrar tres por tienda: `shops/<tienda>/shopify_token`, `pey_api_key` y `pey_webhook_secret`. Las llaves de la app no las pueden cambiar.

## Instalación en cada tienda

Ya Quedó se instala con el flujo OAuth de Shopify (authorization code grant):

1. La tienda abre la app: `GET /app?shop=<tienda>.myshopify.com` la manda a autorizar el permiso `write_orders`, con un `state` firmado que vence en 10 minutos y sirve una sola vez.
2. Shopify regresa a `GET /auth/callback`. Revisamos la firma HMAC de Shopify, el dominio de la tienda y el `state`, cambiamos el `code` por un token que vence en una hora (`expiring=1`) y lo guardamos con su refresh token en SSM (`/yaquedo/shops/<tienda>/shopify_token`). El token se renueva solo; cada renovación guarda el par nuevo.
3. La tienda llega a su página de alta (`/tienda/<sesión>`, firmada, 1 hora): pega su propia API key de pey y el secreto de su webhook. Validamos la llave con una consulta de solo lectura a pey antes de guardarla en SSM, y nunca la volvemos a mostrar. Ahí mismo ve la URL de su webhook: `/webhooks/pey/<tienda>`.
4. Al desinstalar (`app/uninstalled`) se borran de SSM el token de Shopify y las dos llaves de pey de esa tienda.

Cada tienda cobra con su propia llave de pey, y el dinero llega a la cuenta de esa llave. Nunca pasa por nosotros.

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
3. La extensión pide primero el celular, para mandar el cobro a la app del banco (`POST /codi/pn`), y debajo muestra el QR.
4. pey manda `codi.qr.payment_received` o `codi.pn.payment_received` a `/webhooks/pey/<tienda>`. Se verifica con Standard Webhooks y se deduplica por `webhook-id`.
5. Se concilia por ids y `externalMetadata` (nunca por el concepto) y se llama a `orderMarkAsPaid`, con la etiqueta `codi-pagado` y la clave de rastreo en la nota.
6. Un barrido cada 5 minutos le pregunta a pey por pagos cuyo aviso no llegó (`GET /transaction/api-key`) y los procesa igual que un aviso. Después marca los cobros vencidos (pey no avisa cuando un cobro vence) y reintenta lo que Shopify no aceptó.

## Desplegar

Requisitos: Python 3.12, Node 20+, AWS CLI con credenciales, AWS CDK.

    make setup
    make test
    make deploy REGION=<tu-región>

Nosotros desplegamos en `us-east-2`. Para cambiar el plazo de pago o encender la cancelación de pedidos sin pago:

    make deploy REGION=<tu-región> CDK_ARGS="-c plazoPagoHoras=24 -c cancelarSinPago=true"

La salida `ApiUrl` es la base de todas las URLs. Después:

1. Guarda los secretos en SSM (`SecureString`):
   - `/yaquedo/app/token_key` (aleatorio, `openssl rand -hex 32`)
   - `/yaquedo/app/shopify_api_secret`
   - `/yaquedo/app/shopify_client_id`
2. En `shopify-app/shopify.app.toml` pon tu `client_id` y `<ApiUrl>`, y corre `shopify app deploy`.
3. Instala la app en la tienda (abre `<ApiUrl>/app?shop=<tienda>.myshopify.com`). Al terminar llegas a la página de alta: pega tu API key de pey y el secreto del webhook, y en el portal de pey apunta el webhook a la URL que te muestra (`<ApiUrl>/webhooks/pey/<tienda>`).
4. En el editor del checkout, agrega el bloque "Pago desde la app de tu banco" en "Gracias" y en "Estado del pedido", con la URL de la API.
5. Crea el método de pago manual "Paga desde la app de tu banco (CoDi)". El backend reconoce el pedido porque el nombre incluye `codi`.
6. En cualquier pedido del admin, agrega el bloque de apps "Cobro CoDi del pedido".
7. Revisa que `<ApiUrl>/estado` responda.

Los detalles de la app de Shopify (extensiones, `network_access`, pruebas manuales) están en [`shopify-app/README.md`](shopify-app/README.md).

## Qué es real y qué no

- Los cobros son reales y van al ambiente productivo de pey. En la demo, el dinero va a la cuenta de prueba que publica pey.
- Probado con pagos reales de $0.01 desde la app de Banamex: por QR (14-dic-2026) y con el cobro directo al celular (15-dic-2026), en dos tiendas.
- Hallazgos sobre la API que publicaron otros participantes del hackatón (no todos los comprobamos nosotros) y cómo los manejamos:
  - Un cobro sin `numRef` lo rechaza el banco: siempre lo mandamos.
  - Un cobro vencido no manda evento: lo cubre el barrido.
  - El concepto se sanea: no conciliamos por texto.
  - `metadata.clabe` es de quien paga: no la usamos para conciliar.
- El código nunca llama a `POST /bank-account`.
- Ya Quedó nunca recibe ni guarda el dinero: va directo de la cuenta del cliente a la de la tienda.
- Los números de `/estado` incluyen los pagos de prueba del equipo y de quien pruebe las tiendas de demostración.

## Licencia y componentes de terceros

El código de Ya Quedó no tiene licencia abierta: todos los derechos reservados (ver [`LICENSE`](LICENSE)). Lo hicimos así a propósito. Si gana el Shopify Bounty, la sección 15 de las [Reglas del Hackatón](https://hackatonmexico.com/reglas) pide cederle a pey los derechos patrimoniales del entregable, y una licencia abierta dada antes le habría dado a cualquiera los mismos permisos.

Lo que usa de terceros, cada cosa con su propia licencia (revisadas en los metadatos de cada paquete el 14-dic-2026). Todas permiten usarlas dentro de un producto cedido o cerrado:

| Componente | Para qué | Licencia | Dónde corre |
| --- | --- | --- | --- |
| [`standardwebhooks`](https://pypi.org/project/standardwebhooks/) 1.4.2 | Verificar la firma de los avisos de pey | MIT | Lambda |
| [`segno`](https://pypi.org/project/segno/) 1.6.6 | Dibujar el QR en la página de pago | BSD | Lambda |
| `boto3` | DynamoDB y SSM | Apache-2.0 | Lambda (viene en el runtime) |
| [`aws-cdk-lib`](https://pypi.org/project/aws-cdk-lib/) 2 y `constructs` 10 | Definir la infraestructura | Apache-2.0 | Solo al desplegar |
| [`@shopify/ui-extensions`](https://www.npmjs.com/package/@shopify/ui-extensions) 2026.10 | Componentes de las extensiones | MIT | Shopify |
| [`preact`](https://www.npmjs.com/package/preact) y [`@preact/signals`](https://www.npmjs.com/package/@preact/signals) | Interfaz de las extensiones | MIT | Shopify |
| `@shopify/cli` | Publicar la app | MIT | Solo al desplegar |
| `pytest` y `moto` | Pruebas | MIT y Apache-2.0 | Solo en pruebas |

Servicios: el API de pey, Shopify y AWS. Todo el código del repo se escribió durante el hackatón, desde el 13-dic-2026.
