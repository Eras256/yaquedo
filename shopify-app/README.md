# App de Shopify de Ya Quedó

App personalizada para una sola tienda, hecha con Shopify CLI (API `2026-10`). Pide solo el scope `write_orders` y trae una extensión, `pago-banco`, para dos páginas:

| Página | Target |
| --- | --- |
| Gracias | `purchase.thank-you.block.render` |
| Estado del pedido | `customer-account.order-status.block.render` |

En la API 2026-10, la página de estado del pedido usa los targets `customer-account.order-status.*`. Ya no existe `purchase.order-status.*`.

## Qué ve quien paga

La extensión lee el token firmado del cobro desde el metafield del pedido `$app.cobro_token` (lo escribe el backend, ver abajo). Si el pedido no tiene token (por ejemplo, porque se pagó con tarjeta), no muestra nada.

- **Con `network_access` aprobado**, la extensión muestra:
  - el monto y el QR (`qrString` dibujado con `s-qr-code`);
  - el estado en vivo, consultando `GET /charges/{token}` cada 3 s hasta que el estado es `PAGADO`;
  - un campo para el celular, que envía `POST /charges/{token}/push`;
  - el botón **Generar un QR nuevo** cuando el estado es `VENCIDO` (llama a `POST /charges/{token}/renew`);
  - un enlace a la página de pago y otro al aviso de privacidad.
- **Sin `network_access`** (plan B): solo muestra el botón **Pagar con la app de tu banco**, que abre `/pagar/{token}` en una pestaña nueva.

Las rutas y los campos (`estado`, `monto`, `pedido`, `expiraEn`, `qrString`, `telefono`, `error`) son los de `backend/handlers/pay_api.py`. El API Gateway ya tiene CORS con `*` para GET y POST con `content-type`, que es lo que Shopify exige porque las extensiones hacen sus peticiones con origen `null`.

### ¿`network_access` necesita aprobación?

Sí, pero es automática. Además de `network_access = true` en `shopify.extension.toml`, hay que solicitarlo en el Dev Dashboard: **Apps → Ya Quedó → Settings → Access requests → network access**. La extensión revisa en tiempo de ejecución si la capacidad está concedida (`useExtensionCapability('network_access')`). Si no lo está, usa el plan B sin cambiar código.

## Dependencia del backend: el token en el pedido

Hoy el backend crea el cobro al recibir `orders/create`, pero no deja el token en ningún lugar que la extensión pueda leer. La API pública es por token firmado, nunca por id de pedido. Hace falta que el backend guarde el token en un metafield del pedido que sea de la app:

- `namespace`: `$app`
- `key`: `cobro_token`
- `type`: `single_line_text_field`
- `value`: `firmar_token(chargeId, llave_tokens())`

El cambio está propuesto a Gio en el PR. Esta carpeta no toca `backend/`.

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

## Pruebas manuales

1. Haz un pedido de prueba con el método manual.
2. La página de Gracias debe mostrar el QR y el texto "Esperando tu pago…".
3. Escribe un celular de 10 dígitos y elige "Mandar el cobro a mi celular". Debe aparecer "Listo. Abre la app de tu banco…".
4. Espera a que venza el QR (15 min) o simúlalo en DynamoDB. Debe salir "El código QR venció" y el botón "Generar un QR nuevo".
5. Paga, o simula el webhook de pago. En unos 3 s debe aparecer "¡Pago recibido! Ya quedó.".
6. Abre la página de estado del pedido. Debe mostrar el mismo cobro.
