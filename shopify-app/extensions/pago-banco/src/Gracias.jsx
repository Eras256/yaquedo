// Target purchase.thank-you.block.render: página de "Gracias".
// Aquí el pedido todavía no existe, así que el metafield $app.cobro_token no se puede leer.
// Buscamos el cobro con el id del pedido y su número de confirmación (GET /charges/por-pedido).
import '@shopify/ui-extensions/preact';
import {render} from 'preact';
import {useExtensionCapability, useSettings} from '@shopify/ui-extensions/checkout/preact';

import {CobroPorPedido} from './Cobro.jsx';

export default function extension() {
  render(<Extension />, document.body);
}

function Extension() {
  // El método "Paga desde la app de tu banco (CoDi)" es un pago manual; con tarjeta no hay cobro que buscar.
  const pagos = shopify.selectedPaymentOptions.value || [];
  const confirmacion = shopify.orderConfirmation.value;
  const {api_url: apiUrl} = useSettings();
  const enVivo = useExtensionCapability('network_access');
  const tienda = shopify.shop.myshopifyDomain;
  const cuentaUrl = shopify.shop.storefrontUrl
    ? `${shopify.shop.storefrontUrl.replace(/\/+$/, '')}/account`
    : null;
  if (pagos.length && !pagos.some((p) => p.type === 'manualPayment')) return null;
  return (
    <CobroPorPedido
      orderGid={confirmacion?.order?.id}
      confirmacion={confirmacion?.number}
      tienda={tienda}
      cuentaUrl={cuentaUrl}
      apiUrl={apiUrl}
      enVivo={enVivo}
    />
  );
}
