// Interfaz del cobro, compartida por la página de "Gracias" y la de estado del pedido.
// Usa las mismas rutas y campos que backend/handlers/pay_api.py:
//   GET  /charges/{token}         -> {estado, monto, pedido, expiraEn, qrString?, qrSvg?}
//   POST /charges/{token}/push    {telefono} -> {enviado: true} | {error}
//   POST /charges/{token}/renew   -> la misma vista que GET (solo si estado = VENCIDO)
//   GET  /pagar/{token}           página de pago (plan B, sin network_access)
//   GET  /privacidad              aviso de privacidad
import {useEffect, useState} from 'preact/hooks';

export const NAMESPACE = '$app';
export const KEY = 'cobro_token';

const CADA_MS = 3000;
// Dejamos de consultar a los 30 min para no quedarnos sondeando para siempre;
// quien paga puede reanudar con un botón.
const MAXIMO_MS = 30 * 60 * 1000;

export function base(apiUrl) {
  return (apiUrl || '').trim().replace(/\/+$/, '');
}

export function urlPagina(apiUrl, token) {
  return `${base(apiUrl)}/pagar/${encodeURIComponent(token)}`;
}

/** Deja solo los 10 dígitos del celular; acepta +52 y el antiguo 521. */
export function normalizarCelular(texto) {
  let d = (texto || '').replace(/\D/g, '');
  if (d.length === 12 && d.startsWith('52')) d = d.slice(2);
  else if (d.length === 13 && d.startsWith('521')) d = d.slice(3);
  return d;
}

// En "Gracias" el pedido aún no existe: buscamos el cobro por id + número de confirmación.
const PREPARANDO_CADA_MS = 2000;
const PREPARANDO_MAXIMO_MS = 60 * 1000;

function idNumerico(orderGid) {
  return (orderGid || '').split('/').pop();
}

function consultaPorPedido(apiUrl, ruta, orderGid, confirmacion, tienda) {
  const q = `c=${encodeURIComponent(confirmacion)}&t=${encodeURIComponent(tienda)}`;
  return `${base(apiUrl)}/${ruta}/por-pedido/${encodeURIComponent(idNumerico(orderGid))}?${q}`;
}

export function CobroPorPedido({orderGid, confirmacion, tienda, cuentaUrl, apiUrl, enVivo}) {
  if (!orderGid || !confirmacion || !tienda || !base(apiUrl)) return null;
  if (!enVivo) {
    return (
      <s-stack gap="base">
        <s-heading>Falta tu pago</s-heading>
        <s-paragraph>
          Para terminar tu compra, paga desde la app de tu banco. Te llevamos a una página con el
          código QR y el estado de tu pago.
        </s-paragraph>
        <s-button
          href={consultaPorPedido(apiUrl, 'pagar', orderGid, confirmacion, tienda)}
          target="_blank"
          variant="primary"
        >
          Pagar con la app de tu banco
        </s-button>
      </s-stack>
    );
  }
  return (
    <BuscarCobro
      url={consultaPorPedido(apiUrl, 'charges', orderGid, confirmacion, tienda)}
      cuentaUrl={cuentaUrl}
      apiUrl={apiUrl}
    />
  );
}

function BuscarCobro({url, cuentaUrl, apiUrl}) {
  const [token, setToken] = useState(null);
  const [agotado, setAgotado] = useState(false);
  const [ronda, setRonda] = useState(0);

  useEffect(() => {
    let activo = true;
    let timer;
    const inicio = Date.now();
    setAgotado(false);

    async function buscar() {
      try {
        const r = await fetch(url);
        if (!activo) return;
        if (r.ok) {
          const j = await r.json();
          if (activo && j.token) {
            setToken(j.token);
            return;
          }
        }
      } catch (e) {
        // Sin red o el webhook orders/create aún no termina: se reintenta igual.
      }
      if (!activo) return;
      if (Date.now() - inicio < PREPARANDO_MAXIMO_MS) timer = setTimeout(buscar, PREPARANDO_CADA_MS);
      else setAgotado(true);
    }

    buscar();
    return () => {
      activo = false;
      clearTimeout(timer);
    };
  }, [url, ronda]);

  if (token) return <CobroEnVivo apiUrl={apiUrl} token={token} />;

  if (agotado) {
    return (
      <s-stack gap="base">
        <s-banner tone="warning" heading="Tu cobro está tardando en aparecer">
          <s-paragraph>
            No vuelvas a comprar. Puedes pagar desde el estado de tu pedido; también te llega el
            enlace en el correo de confirmación.
          </s-paragraph>
        </s-banner>
        {cuentaUrl && (
          <s-button href={cuentaUrl} target="_blank" variant="primary">
            Ver el estado de mi pedido
          </s-button>
        )}
        <s-button variant="secondary" onClick={() => setRonda((n) => n + 1)}>
          Buscar mi cobro de nuevo
        </s-button>
      </s-stack>
    );
  }

  return (
    <s-stack gap="base" direction="inline" alignItems="center">
      <s-spinner accessibilityLabel="Preparando tu cobro" />
      <s-text>Preparando tu cobro…</s-text>
    </s-stack>
  );
}

export function Cobro({token, apiUrl, enVivo}) {
  if (!token || !base(apiUrl)) return null;
  if (!enVivo) return <SoloBoton apiUrl={apiUrl} token={token} />;
  return <CobroEnVivo apiUrl={apiUrl} token={token} />;
}

function BotonPagina({apiUrl, token, variant = 'primary', children}) {
  return (
    <s-button href={urlPagina(apiUrl, token)} target="_blank" variant={variant}>
      {children}
    </s-button>
  );
}

// Plan B: sin network_access solo enlazamos a la página que sirve el backend.
function SoloBoton({apiUrl, token}) {
  return (
    <s-stack gap="base">
      <s-heading>Falta tu pago</s-heading>
      <s-paragraph>
        Para terminar tu compra, paga desde la app de tu banco. Te llevamos a una página con el
        código QR y el estado de tu pago.
      </s-paragraph>
      <BotonPagina apiUrl={apiUrl} token={token}>
        Pagar con la app de tu banco
      </BotonPagina>
    </s-stack>
  );
}

function CobroEnVivo({apiUrl, token}) {
  const api = `${base(apiUrl)}/charges/${encodeURIComponent(token)}`;
  const [cargo, setCargo] = useState(null);
  const [falla, setFalla] = useState(null); // null | 'red' | 'noEncontrado'
  const [pausado, setPausado] = useState(false);
  const [ronda, setRonda] = useState(0);

  useEffect(() => {
    let activo = true;
    let timer;
    const inicio = Date.now();
    setPausado(false);

    async function consultar() {
      try {
        const r = await fetch(api);
        if (!activo) return;
        if (r.status === 404) {
          setFalla('noEncontrado');
          return;
        }
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const c = await r.json();
        if (!activo) return;
        setCargo(c);
        setFalla(null);
        if (c.estado === 'PAGADO') return;
      } catch (e) {
        if (!activo) return;
        setFalla('red');
      }
      if (Date.now() - inicio < MAXIMO_MS) timer = setTimeout(consultar, CADA_MS);
      else setPausado(true);
    }

    consultar();
    return () => {
      activo = false;
      clearTimeout(timer);
    };
  }, [api, ronda]);

  if (falla === 'noEncontrado') return null;

  if (!cargo) {
    if (falla === 'red') {
      return (
        <s-stack gap="base">
          <s-banner tone="warning" heading="No pudimos cargar tu cobro aquí">
            <s-paragraph>Puedes pagar desde otra página, con el mismo código QR.</s-paragraph>
          </s-banner>
          <BotonPagina apiUrl={apiUrl} token={token}>
            Pagar con la app de tu banco
          </BotonPagina>
        </s-stack>
      );
    }
    return (
      <s-stack gap="base" direction="inline" alignItems="center">
        <s-spinner accessibilityLabel="Cargando" />
        <s-text>Cargando tu cobro…</s-text>
      </s-stack>
    );
  }

  return (
    <s-stack gap="base">
      <Estado
        cargo={cargo}
        api={api}
        onCargo={(c) => {
          setCargo(c);
          setRonda((n) => n + 1);
        }}
      />
      {falla === 'red' && cargo.estado !== 'PAGADO' && (
        <s-text tone="warning">Se perdió la conexión. Reintentando…</s-text>
      )}
      {pausado && cargo.estado !== 'PAGADO' && (
        <s-button variant="secondary" onClick={() => setRonda((n) => n + 1)}>
          Revisar mi pago de nuevo
        </s-button>
      )}
      {cargo.estado !== 'PAGADO' && (
        <s-stack gap="small-200">
          <s-text type="small">¿Prefieres pagar en otra página?</s-text>
          <BotonPagina apiUrl={apiUrl} token={token} variant="secondary">
            Abrir la página de pago
          </BotonPagina>
        </s-stack>
      )}
      <s-link href={`${base(apiUrl)}/privacidad`} target="_blank">
        Aviso de privacidad
      </s-link>
    </s-stack>
  );
}

function Estado({cargo, api, onCargo}) {
  const monto = `$${cargo.monto} MXN`;
  const pedido = cargo.pedido ? ` del pedido ${cargo.pedido}` : '';

  if (cargo.estado === 'PAGADO') {
    return (
      <s-stack gap="base">
        <s-banner tone="success" heading="¡Pago recibido! Ya quedó.">
          <s-paragraph>
            La tienda ya tiene tu pago de {monto}
            {pedido}. No tienes que hacer nada más.
          </s-paragraph>
        </s-banner>
        {cargo.pagosDobles > 0 && (
          <s-banner tone="warning" heading={`Recibimos ${cargo.pagosDobles + 1} pagos por este pedido`}>
            <s-paragraph>
              No pagues otra vez. La tienda ya sabe que pagaste de más y te devolverá la diferencia.
            </s-paragraph>
          </s-banner>
        )}
      </s-stack>
    );
  }

  if (cargo.estado === 'VENCIDO') {
    return <Vencido cargo={cargo} monto={monto} api={api} onCargo={onCargo} />;
  }

  if (cargo.estado === 'PENDIENTE') {
    return <Pendiente cargo={cargo} monto={monto} pedido={pedido} api={api} />;
  }

  if (cargo.estado === 'CANCELADO') {
    return (
      <s-banner tone="warning" heading="Este pedido se canceló">
        <s-paragraph>No pagues. Si ya pagaste, la tienda te devolverá tu dinero por transferencia.</s-paragraph>
      </s-banner>
    );
  }

  // MONTO_DISTINTO u otro estado: que nadie pague dos veces.
  return (
    <s-banner tone="info" heading="Estamos revisando tu pago">
      <s-paragraph>
        Si ya pagaste, no vuelvas a pagar. La tienda revisará tu pago y te contactará si hace falta.
      </s-paragraph>
    </s-banner>
  );
}

// Cuenta regresiva: el servidor manda los segundos que le quedan al QR en cada consulta;
// entre consultas, restamos aquí cada segundo.
function useCuentaRegresiva(segundos) {
  const [quedan, setQuedan] = useState(segundos || 0);
  useEffect(() => {
    const fin = Date.now() + (segundos || 0) * 1000;
    setQuedan(Math.max(0, Math.round((fin - Date.now()) / 1000)));
    const t = setInterval(() => setQuedan(Math.max(0, Math.round((fin - Date.now()) / 1000))), 1000);
    return () => clearInterval(t);
  }, [segundos]);
  return `${Math.floor(quedan / 60)}:${String(quedan % 60).padStart(2, '0')}`;
}

function Pendiente({cargo, monto, pedido, api}) {
  const reloj = useCuentaRegresiva(cargo.expiraEn);
  const [pushHecho, setPushHecho] = useState(false);
  return (
    <s-stack gap="base">
      <s-heading>
        Paga {monto}
        {pedido} desde la app de tu banco
      </s-heading>
      {pushHecho ? (
        <s-banner tone="success" heading="Te mandamos el cobro a la app de tu banco">
          <s-paragraph>Acéptalo ahí. No escanees también el QR, para no pagar dos veces.</s-paragraph>
        </s-banner>
      ) : (
        <Celular api={api} onEnviado={() => setPushHecho(true)} />
      )}
      <s-divider />
      <s-text type="strong">{pushHecho ? '¿No te llegó? Escanea el QR' : 'O escanea el QR desde otro dispositivo'}</s-text>
      <s-text>Abre la app de tu banco, elige pagar con código QR, escanéalo y confirma el pago.</s-text>
      {cargo.qrString && (
        <s-qr-code content={cargo.qrString} accessibilityLabel={`Código QR para pagar ${monto}`} />
      )}
      <s-text>
        Esperando tu pago… El código vence en {reloj}. Si vence, te damos uno nuevo solo. Esta sección
        se actualiza sola.
      </s-text>
    </s-stack>
  );
}

function Celular({api, onEnviado}) {
  const [telefono, setTelefono] = useState('');
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState(null); // {tono, texto}
  const [enviando, setEnviando] = useState(false);

  async function enviar() {
    const digitos = normalizarCelular(telefono);
    if (digitos.length !== 10) {
      setError('Escribe los 10 dígitos de tu celular.');
      return;
    }
    setError('');
    setAviso(null);
    setEnviando(true);
    try {
      const r = await fetch(`${api}/push`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({telefono: digitos}),
      });
      const j = await r.json().catch(() => ({}));
      if (r.ok) {
        onEnviado();
      } else {
        setAviso({tono: 'critical', texto: j.error || 'No se pudo enviar el cobro. Intenta de nuevo.'});
      }
    } catch (e) {
      setAviso({tono: 'critical', texto: 'No se pudo enviar el cobro. Revisa tu conexión.'});
    } finally {
      setEnviando(false);
    }
  }

  return (
    <s-stack gap="base">
      <s-text>Escribe tu celular y el cobro te llega a la app de tu banco, sin escanear nada.</s-text>
      <s-text-field
        label="Tu celular (10 dígitos)"
        autocomplete="tel-national"
        maxLength={16}
        value={telefono}
        error={error}
        onInput={(e) => setTelefono(e.currentTarget.value)}
      />
      <s-button variant="primary" loading={enviando} onClick={enviar}>
        Mandar el cobro a mi celular
      </s-button>
      {aviso && <s-text tone={aviso.tono}>{aviso.texto}</s-text>}
      <s-text type="small">Usamos tu número solo para este cobro y no lo guardamos.</s-text>
    </s-stack>
  );
}

// Si el QR vence con el cliente todavía en la página, damos uno nuevo sin que tenga que
// pedirlo, hasta 3 veces por visita. Después queda el botón.
let renovacionesAutomaticas = 0;
const MAXIMO_AUTOMATICAS = 3;

function Vencido({cargo, monto, api, onCargo}) {
  const [generando, setGenerando] = useState(false);
  const [error, setError] = useState('');
  const quedan = cargo.renovacionesRestantes ?? 1;

  useEffect(() => {
    if (quedan > 0 && renovacionesAutomaticas < MAXIMO_AUTOMATICAS) {
      renovacionesAutomaticas += 1;
      renovar();
    }
  }, []);

  async function renovar() {
    setGenerando(true);
    setError('');
    try {
      const r = await fetch(`${api}/renew`, {method: 'POST'});
      const j = await r.json().catch(() => ({}));
      if (r.ok) onCargo(j);
      else if (r.status === 409) onCargo(null);
      else setError(j.error || 'No pudimos generar un QR nuevo. Intenta de nuevo.');
    } catch (e) {
      setError('No pudimos generar un QR nuevo. Revisa tu conexión.');
    } finally {
      setGenerando(false);
    }
  }

  if (quedan <= 0) {
    return (
      <s-banner tone="warning" heading="Este cobro ya no puede generar más códigos">
        <s-paragraph>Escríbele a la tienda para terminar tu compra de {monto}.</s-paragraph>
      </s-banner>
    );
  }

  return (
    <s-stack gap="base">
      <s-banner tone="warning" heading="El código QR venció">
        <s-paragraph>
          {generando ? 'Generando uno nuevo…' : `Genera uno nuevo para pagar ${monto} desde la app de tu banco.`}
        </s-paragraph>
      </s-banner>
      <s-button variant="primary" loading={generando} onClick={renovar}>
        Generar un QR nuevo
      </s-button>
      {error && <s-text tone="critical">{error}</s-text>}
    </s-stack>
  );
}
