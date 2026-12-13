// Target purchase.thank-you.block.render: página de "Gracias".
import '@shopify/ui-extensions/preact';
import {render} from 'preact';
import {
  useAppMetafields,
  useExtensionCapability,
  useSettings,
} from '@shopify/ui-extensions/checkout/preact';

import {Cobro, KEY, NAMESPACE} from './Cobro.jsx';

export default function extension() {
  render(<Extension />, document.body);
}

function Extension() {
  // El backend guarda el token al recibir orders/create; appMetafields se actualiza solo
  // si llega después de que se abrió la página.
  const [entrada] = useAppMetafields({type: 'order', namespace: NAMESPACE, key: KEY});
  const {api_url: apiUrl} = useSettings();
  const enVivo = useExtensionCapability('network_access');
  return <Cobro token={entrada?.metafield?.value} apiUrl={apiUrl} enVivo={enVivo} />;
}
