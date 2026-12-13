// Target customer-account.order-status.block.render: página de estado del pedido.
import '@shopify/ui-extensions/preact';
import {render} from 'preact';
import {
  useAppMetafields,
  useExtensionCapability,
  useSettings,
} from '@shopify/ui-extensions/customer-account/preact';

import {Cobro, KEY, NAMESPACE} from './Cobro.jsx';

export default function extension() {
  render(<Extension />, document.body);
}

function Extension() {
  const [entrada] = useAppMetafields({type: 'order', namespace: NAMESPACE, key: KEY});
  const {api_url: apiUrl} = useSettings();
  const enVivo = useExtensionCapability('network_access');
  return <Cobro token={entrada?.metafield?.value} apiUrl={apiUrl} enVivo={enVivo} />;
}
