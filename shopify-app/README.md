# App de Shopify de Ya Quedó

App que se instala con OAuth en cada tienda, hecha con Shopify CLI (API `2026-10`). Pide solo el scope `write_orders` y trae dos extensiones: `bloque-pedido`, el bloque del pedido en el admin (`admin.order-details.block.render`, ver "Después de `deploy`"), y `pago-banco`, para dos páginas:

| Página | Target |
| --- | --- |
| Gracias | `purchase.thank-you.block.render` |
| Estado del pedido | `customer-account.order-status.block.render` |

En la API 2026-10, la página de estado del pedido usa los targets `customer-account.order-status.*`. Ya no existe `purchase.order-status.*`.

## Qué ve quien paga

Cómo encuentra el cobro cada bloque:

- **Gracias** (`purchase.thank-you`): aquí el pedido todavía no existe, así que el metafield no se puede leer. El bloque toma `shopify.orderConfirmation.value.order.id` y `.number` (el número de confirmación, por ejemplo `IKNYZAUIQ`) y consulta `GET /charges/por-pedido/{id}?c={número}&t={tienda}.myshopify.com`. El backend responde la vista y el token solo si el número de confirmación coincide con el del pedido. Mientras el webhook `orders/create` no termina (de 2 a 4 s), responde 404: el bloque reintenta cada 2 s y muestra "Preparando tu cobro…". A los 60 s muestra un aviso con el enlace a la cuenta del cliente.
- **Estado del pedido** (`customer-account.order-status`): el pedido ya existe, así que lee el token del metafield `$app.cobro_token`, que escribe el backend.

Si el pedido se pagó con otro método (por ejemplo, con tarjeta), ningún bloque muestra nada: Gracias solo busca el cobro cuando `shopify.selectedPaymentOptions` incluye un pago `manualPayment`.

- **Con `network_access` aprobado**, la extensión muestra:
  - el monto y el QR (`qrString` dibujado con `s-qr-code`);
  - el estado en vivo, consultando `GET /charges/{token}` cada 3 s hasta que el estado es `PAGADO`;
  - un campo para el celular, que envía `POST /charges/{token}/push`;
  - el botón **Generar un QR nuevo** cuando el estado es `VENCIDO` (llama a `POST /charges/{token}/renew`);
  - un enlace a la página de pago y otro al aviso de privacidad.
- **Sin `network_access`** (plan B): solo muestra el botón **Pagar con la app de tu banco**. Abre `/pagar/{token}` en una pestaña nueva; en Gracias abre `/pagar/por-pedido/{id}?c=…&t=…`, que espera a que exista el cobro y redirige.

Las rutas y los campos (`estado`, `monto`, `pedido`, `expiraEn`, `qrString`, `telefono`, `error`) son los de `backend/handlers/pay_api.py`. El API Gateway ya tiene CORS con `*` para GET y POST con `content-type`, que es lo que Shopify exige porque las extensiones hacen sus peticiones con origen `null`.

### ¿`network_access` necesita aprobación?

Sí, pero es automática. Además de `network_access = true` en `shopify.extension.toml`, hay que solicitarlo en el Dev Dashboard: **Apps → Ya Quedó → Settings → Access requests → network access**. La extensión revisa en tiempo de ejecución si la capacidad está concedida (`useExtensionCapability('network_access')`). Si no lo está, usa el plan B sin cambiar código.

## Del lado del backend

- `orders/create` guarda en el cargo el `confirmation_number` del pedido y escribe el token firmado en el metafield `$app.cobro_token` (`single_line_text_field`).
- `GET /charges/por-pedido/{orderGid}` acepta el GID completo o solo el id numérico. La extensión manda el numérico, porque API Gateway no enruta bien `%2F` dentro de un parámetro de ruta.

## Requisitos

- Node 22.12 o más reciente (lo pide `@shopify/cli` 5).
- Una cuenta en el [Dev Dashboard](https://dev.shopify.com/dashboard) con la app creada y una tienda de desarrollo.
- El stack de CDK desplegado (`make deploy`). Necesitas su salida `ApiUrl`.

## Comandos (en tu computadora, porque piden iniciar sesión en Shopify)

```bash
cd shopify-app
npm install

# 1) Cambia los valores de ejemplo de shopify.app.toml
API_URL="https://XXXX.execute-api.mx-central-1.amazonaws.com"   # salida ApiUrl, sin "/" al final
CLIENT_ID="xxxxxxxxxxxxxxxx"                                    # Dev Dashboard > Ya Quedó > Settings
sed -i.bak -e "s#https://API_URL_DEL_STACK#${API_URL}#g" -e "s#REEMPLAZA_CON_EL_CLIENT_ID#${CLIENT_ID}#" shopify.app.toml
rm shopify.app.toml.bak

# 2) Revisa que compile (no pide sesión)
npx shopify app build

# 3) Prueba en tu tienda de desarrollo (pide sesión)
npx shopify app dev --store TU-TIENDA.myshopify.com

# 4) Publica la configuración, los webhooks y la extensión (pide sesión)
npx shopify app deploy
```

`npm run revisar` compila la extensión con esbuild, sin la CLI y sin sesión. Sirve para ver errores de sintaxis rápido.

## Después de `deploy`, en el admin de la tienda

1. **Método de pago manual**: en Configuración → Pagos → Métodos de pago manuales, crea uno cuyo nombre incluya `codi`. El backend reconoce el pedido porque busca `METODO_PAGO=codi` en `payment_gateway_names`. Quien paga verá ese nombre, así que decide el texto con Gio.
2. **Editor del checkout**: en Configuración → Checkout → Personalizar:
   - en la página **Gracias**, agrega el bloque "Pago desde la app de tu banco", ponlo arriba y llena **URL de la API de Ya Quedó** con la `ApiUrl`;
   - repite lo mismo en la página **Estado del pedido**.
3. **Network access**: confirma que la solicitud está aprobada en el Dev Dashboard (ver arriba).
4. **Bloque del pedido en el admin**: abre cualquier pedido, elige el ícono de bloques de apps y agrega "Cobro CoDi del pedido". Muestra el estado, cómo supimos del pago (aviso de pey confirmado con `GET /transaction/{id}`, consulta mientras el cliente esperaba o barrido), cuánto habría costado ese pedido con tarjeta y lo ahorrado en el mes, la clave de rastreo, los pagos dobles con banco, últimos 4 de la CLABE y rastreo para devolverlos (se leen de pey en cada consulta, no se guardan), el link de pago del cliente con botones para mandarlo por WhatsApp, correo o SMS (se abren en tu app con el mensaje listo; no guardamos el celular ni el correo), los datos para buscar el pago en el CEP de Banxico, el botón "Verificar el pago con pey ahora" y el CSV de pagos CoDi de la tienda para contabilidad (enlace firmado que dura 5 minutos). Si el pedido se cancela (webhook `orders/cancelled`), el cobro se cierra; un pago que llegue después se etiqueta `codi-pago-pedido-cancelado` para devolverlo. Sus llamadas van a `/admin/orders/{id}` con el ID token que Shopify agrega solo, por eso `application_url` tiene que estar en el dominio de la API.

## Pruebas manuales

1. Haz un pedido de prueba con el método manual.
2. La página de Gracias debe mostrar el QR y el texto "Esperando tu pago…".
3. Escribe un celular de 10 dígitos y elige "Mandar el cobro a mi celular". Debe aparecer "Te mandamos el cobro a la app de tu banco", con el aviso de no escanear también el QR. Un segundo envío antes de un minuto responde "Ya te mandamos el cobro".
4. Espera a que venza el QR (15 min) o simúlalo en DynamoDB. La cuenta regresiva llega a 0:00 y sale un QR nuevo solo (hasta 3 veces por visita); después, el botón "Generar un QR nuevo".
5. Paga, o simula el webhook de pago. En unos 3 s debe aparecer "¡Pago recibido! Ya quedó.".
6. Abre la página de estado del pedido. Debe mostrar el mismo cobro.
7. Paga dos veces el mismo QR. El cliente ve "Recibimos 2 pagos por este pedido" y el bloque del admin muestra el segundo pago con sus datos para devolverlo.
