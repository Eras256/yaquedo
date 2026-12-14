// Bloque "Cobro CoDi" en la página del pedido, en el admin de Shopify.
// Las rutas son relativas: Shopify las resuelve contra la URL de la app (nuestra API) y les
// agrega solo un ID token en el encabezado Authorization (backend/yaquedo/id_token.py).
//   GET  /admin/orders/{orderId}         estado, clave de rastreo, pagos dobles, link de pago
//   POST /admin/orders/{orderId}/verify  le pregunta a pey ahora mismo y devuelve lo mismo
import {render} from 'preact';
import {useEffect, useState} from 'preact/hooks';

export default async () => {
  render(<Bloque />, document.body);
};

const ESTADOS = {
  PAGADO: {tono: 'success', texto: 'Pagado con CoDi'},
  PENDIENTE: {tono: 'attention', texto: 'Esperando el pago'},
  VENCIDO: {tono: 'warning', texto: 'QR vencido, sin pago'},
  MONTO_DISTINTO: {tono: 'critical', texto: 'Pagó otro monto'},
};

function idPedido() {
  const gid = shopify.data.selected?.[0]?.id || '';
  return gid.split('/').pop();
}

function Bloque() {
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState('');
  const [verificando, setVerificando] = useState(false);
  const id = idPedido();

  async function pedir(metodo) {
    const r = await fetch(`/admin/orders/${encodeURIComponent(id)}${metodo === 'POST' ? '/verify' : ''}`, {
      method: metodo,
    });
    if (r.status === 404) return null;
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'No pudimos leer el cobro.');
    return j;
  }

  useEffect(() => {
    if (!id) return;
    pedir('GET')
      .then((j) => setDatos(j || {sinCobro: true}))
      .catch((e) => setError(e.message));
  }, [id]);

  async function verificar() {
    setVerificando(true);
    setError('');
    try {
      setDatos((await pedir('POST')) || {sinCobro: true});
    } catch (e) {
      setError(e.message);
    } finally {
      setVerificando(false);
    }
  }

  if (!datos && !error) {
    return (
      <s-admin-block heading="Cobro CoDi">
        <s-text>Cargando…</s-text>
      </s-admin-block>
    );
  }
  if (datos?.sinCobro) {
    return (
      <s-admin-block heading="Cobro CoDi">
        <s-text>Este pedido no se pagó con "Paga desde la app de tu banco (CoDi)".</s-text>
      </s-admin-block>
    );
  }
  if (!datos) {
    return (
      <s-admin-block heading="Cobro CoDi">
        <s-banner tone="critical">{error}</s-banner>
      </s-admin-block>
    );
  }

  const estado = ESTADOS[datos.estado] || {tono: 'info', texto: datos.estado};
  return (
    <s-admin-block heading="Cobro CoDi">
      <s-stack gap="base">
        <s-stack direction="inline" gap="base" alignItems="center">
          <s-badge tone={estado.tono}>{estado.texto}</s-badge>
          <s-text>${datos.monto} MXN</s-text>
        </s-stack>

        {datos.claveRastreo && (
          <s-text>
            Clave de rastreo: {datos.claveRastreo}
            {datos.pagadoEl ? ` · ${fecha(datos.pagadoEl)}` : ''}
          </s-text>
        )}

        {datos.pagosDobles.length > 0 && (
          <s-banner tone="warning" heading={`El cliente pagó ${datos.pagosDobles.length + 1} veces`}>
            <s-stack gap="small">
              <s-paragraph>
                El pedido quedó pagado con el primer pago. Devuelve este desde tu banco o la app de pey:
              </s-paragraph>
              {datos.pagosDobles.map((p, i) => (
                <Pago key={i} pago={p} />
              ))}
            </s-stack>
          </s-banner>
        )}

        {datos.pagosMontoDistinto.length > 0 && (
          <s-banner tone="critical" heading="Llegó un pago por otro monto">
            <s-stack gap="small">
              <s-paragraph>No marcamos el pedido como pagado. Revísalo con el cliente:</s-paragraph>
              {datos.pagosMontoDistinto.map((p, i) => (
                <Pago key={i} pago={p} />
              ))}
            </s-stack>
          </s-banner>
        )}

        {datos.linkDePago && (
          <s-stack gap="small">
            <s-text>Si el cliente no terminó de pagar, mándale su página de pago:</s-text>
            <s-link href={datos.linkDePago} target="_blank">
              Abrir la página de pago del cliente
            </s-link>
          </s-stack>
        )}

        {datos.estado !== 'PAGADO' && (
          <s-button loading={verificando} onClick={verificar}>
            Verificar el pago con pey ahora
          </s-button>
        )}
        {error && <s-text tone="critical">{error}</s-text>}
        <s-text tone="subdued">
          QR generados: {datos.qrGenerados} · Cobros al celular: {datos.cobrosAlCelular}
        </s-text>
      </s-stack>
    </s-admin-block>
  );
}

function Pago({pago}) {
  if (!pago.disponible) return <s-text>Un pago que pey no nos dejó leer ahora. Revísalo en pey.</s-text>;
  return (
    <s-text>
      ${pago.monto} MXN · {pago.banco}
      {pago.cuenta ? ` ${pago.cuenta}` : ''} · rastreo {pago.claveRastreo}
      {pago.fecha ? ` · ${fecha(pago.fecha)}` : ''}
    </s-text>
  );
}

function fecha(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString('es-MX', {timeZone: 'America/Mexico_City', dateStyle: 'medium', timeStyle: 'short'});
}
