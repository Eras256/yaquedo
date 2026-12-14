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
  CANCELADO: {tono: 'info', texto: 'Pedido cancelado, cobro cerrado'},
};

function idPedido() {
  const gid = shopify.data.selected?.[0]?.id || '';
  return gid.split('/').pop();
}

function Bloque() {
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState('');
  const [verificando, setVerificando] = useState(false);
  const [csv, setCsv] = useState(null); // null | 'cargando' | url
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

  async function pedirCsv() {
    setCsv('cargando');
    try {
      const r = await fetch('/admin/export', {method: 'POST'});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || 'No pudimos preparar el archivo.');
      setCsv(j.url);
    } catch (e) {
      setCsv(null);
      setError(e.message);
    }
  }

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

        {datos.verificacion && (
          <s-banner tone="success" heading={datos.verificacion.confirmadoEnPey
            ? 'Pago confirmado dos veces, sin capturas'
            : 'Pago confirmado por aviso firmado de pey'}>
            <s-paragraph>
              {datos.verificacion.como}
              {datos.verificacion.confirmadoEnPey
                ? '. Antes de marcar el pedido le preguntamos a pey por esa transacción y la confirmó pagada por el mismo monto.'
                : '.'}{' '}
              Nunca usamos una captura de pantalla del cliente.
            </s-paragraph>
          </s-banner>
        )}

        {datos.pago?.disponible && (
          <s-stack gap="small">
            <s-text>
              Pagó desde {datos.pago.banco}
              {datos.pago.cuenta ? ` ${datos.pago.cuenta}` : ''}.
            </s-text>
            <s-text tone="subdued">
              Para buscarlo en el CEP de Banxico: fecha {soloFecha(datos.pago.fecha)}, clave de rastreo{' '}
              {datos.pago.claveRastreo}, emisor {datos.pago.banco}, monto ${datos.pago.monto}; receptor y cuenta
              beneficiaria son los de tu cuenta CoDi en pey.
            </s-text>
            <s-link href="https://www.banxico.org.mx/cep/" target="_blank">
              Abrir el CEP de Banxico
            </s-link>
          </s-stack>
        )}

        {datos.sinPagoDesde && ['PENDIENTE', 'VENCIDO'].includes(datos.estado) && (
          <s-banner tone="warning" heading="Pasó el plazo sin pago">
            <s-paragraph>
              Lo etiquetamos codi-sin-pago. El cobro sigue abierto: si el cliente paga, se marca solo. Mándale el
              link o cancela el pedido para liberar el inventario.
            </s-paragraph>
          </s-banner>
        )}

        {datos.pedidoCancelado && datos.estado === 'PAGADO' && (
          <s-banner tone="info" heading="Este pedido se canceló después de pagarse">
            <s-paragraph>Devuelve el pago desde Shopify o por transferencia, como hagas tus reembolsos.</s-paragraph>
          </s-banner>
        )}

        {datos.pagosPedidoCancelado.length > 0 && (
          <s-banner tone="warning" heading="Llegó un pago a este pedido cancelado">
            <s-stack gap="small">
              <s-paragraph>No se marcó como pagado. Devuélvelo desde tu banco o la app de pey:</s-paragraph>
              {datos.pagosPedidoCancelado.map((p, i) => (
                <Pago key={i} pago={p} />
              ))}
            </s-stack>
          </s-banner>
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

        {datos.compartir && (
          <s-stack gap="small">
            <s-text>Si el cliente no terminó de pagar, mándale su link de pago:</s-text>
            <s-stack direction="inline" gap="small">
              <s-button href={datos.compartir.whatsapp} target="_blank">
                WhatsApp
              </s-button>
              <s-button href={datos.compartir.correo} target="_blank">
                Correo
              </s-button>
              <s-button href={datos.compartir.sms} target="_blank">
                SMS
              </s-button>
              <s-button href={datos.linkDePago} target="_blank" variant="tertiary">
                Ver la página
              </s-button>
            </s-stack>
            <s-text tone="subdued">{datos.linkDePago}</s-text>
          </s-stack>
        )}

        {datos.comisionTarjetaNoPagada && (
          <s-text>
            Con tarjeta, este pedido te habría costado ${datos.comisionTarjetaNoPagada} MXN de comisión.
          </s-text>
        )}
        {datos.ahorro && datos.ahorro.pedidos > 0 && (
          <s-text tone="subdued">
            Este mes: {datos.ahorro.pedidos} pedidos pagados con CoDi, ${datos.ahorro.cobradoMxn} MXN cobrados y $
            {datos.ahorro.comisionNoPagadaMxn} MXN de comisión de tarjeta que no pagaste. Tarifa de referencia:{' '}
            {datos.ahorro.tarifa}, según shopify.com/mx/precios ({datos.ahorro.leida}). pey hoy no cobra comisión por cobro; tu banco podría cobrar por recibir transferencias.
          </s-text>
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
        {typeof csv === 'string' && csv.startsWith('http') ? (
          <s-link href={csv} target="_blank">
            Descargar el CSV (el enlace dura 5 minutos)
          </s-link>
        ) : (
          <s-button variant="tertiary" loading={csv === 'cargando'} onClick={pedirCsv}>
            Pagos CoDi de la tienda en CSV, para tu contabilidad
          </s-button>
        )}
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

function soloFecha(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return iso || 'sin dato';
  return d.toLocaleDateString('es-MX', {timeZone: 'America/Mexico_City', dateStyle: 'medium'});
}

function fecha(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString('es-MX', {timeZone: 'America/Mexico_City', dateStyle: 'medium', timeStyle: 'short'});
}
