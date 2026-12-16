"""Instalación en cualquier tienda (OAuth, authorization code grant) y alta de la llave de pey.

GET  /app                 La URL de la app. Shopify la abre con ?shop=&hmac=&timestamp=. Con firma válida y la
                          tienda ya instalada, manda a su página de alta; si no, empieza el OAuth.
GET  /auth/callback       Shopify regresa con ?code=&hmac=&shop=&state=&timestamp=. Se revisan la firma, la
                          tienda y el state (firmado, de un solo uso, 10 min); se cambia el code por un token
                          offline que vence (expiring=1) y se guarda en SSM.
GET  /tienda/{sesion}     Página de alta: estado de la tienda, URL del webhook de pey y formulario de la llave.
POST /tienda/{sesion}     Guarda la llave de pey y el secreto del webhook, después de probar la llave con pey.

La sesión es un enlace firmado que dura 1 h y solo se entrega después de una firma válida de Shopify.
Fuentes: shopify.dev/docs/apps/build/authentication-authorization/access-tokens/authorization-code-grant"""

import base64
import hashlib
import hmac
import html as html_lib
import json
import logging
import re
import secrets as aleatorio
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from yaquedo import admin, cargos, datos, pey, secretos, sincronizar, token_shopify
from yaquedo.firmas import firmar_token
from yaquedo.http import cuerpo_crudo, html

log = logging.getLogger()

TIENDA = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9\-]*\.myshopify\.com$")
SCOPES = "write_orders"
VIGENCIA_STATE = 600
VIGENCIA_SESION = 3600


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _firmar(texto: str) -> str:
    return _b64(hmac.new(secretos.llave_tokens().encode(), texto.encode(), hashlib.sha256).digest())[:32]


def firma_shopify_valida(params: dict, secreto: str) -> bool:
    """Se quita hmac, se ordenan los demás parámetros y se firma "k=v&k=v" con el client secret (HMAC-SHA256 hex)."""
    recibido = params.get("hmac") or ""
    if not recibido or not secreto:
        return False
    texto = "&".join(f"{k}={v}" for k, v in sorted(params.items()) if k not in ("hmac", "signature"))
    esperado = hmac.new(secreto.encode(), texto.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, recibido)


def _state(dominio: str, ahora: int) -> str:
    nonce = aleatorio.token_urlsafe(16)
    cuerpo = f"{nonce}.{ahora + VIGENCIA_STATE}.{dominio}"
    return f"{cuerpo}.{_firmar('state:' + cuerpo)}"


def _leer_state(state: str, dominio: str, ahora: int) -> bool:
    cuerpo, _, firma = (state or "").rpartition(".")
    partes = cuerpo.split(".", 2)
    if len(partes) != 3 or not hmac.compare_digest(firma, _firmar("state:" + cuerpo)):
        return False
    nonce, vence, tienda = partes
    if not vence.isdigit() or int(vence) < ahora or tienda != dominio:
        return False
    return datos.registrar_evento(f"oauth:{nonce}", "oauth", tienda, "state")   # de un solo uso


def sesion(shop: str, ahora: int) -> str:
    cuerpo = f"{shop}.{ahora + VIGENCIA_SESION}"
    return f"{cuerpo}.{_firmar('tienda:' + cuerpo)}"


def leer_sesion(valor: str, ahora: int) -> str | None:
    cuerpo, _, firma = (valor or "").rpartition(".")
    shop, _, vence = cuerpo.rpartition(".")
    if not shop or not vence.isdigit() or int(vence) < ahora:
        return None
    return shop if hmac.compare_digest(firma, _firmar("tienda:" + cuerpo)) else None


def _shop_id(dominio: str) -> str:
    return dominio.removesuffix(".myshopify.com")


def _redirigir(url: str) -> dict:
    return {"statusCode": 302, "headers": {"Location": url, "Cache-Control": "no-store"}, "body": ""}


def _api(event: dict) -> str:
    return f"https://{(event.get('requestContext') or {}).get('domainName', '')}"


def _cambiar_code(dominio: str, code: str) -> dict:
    cuerpo = urllib.parse.urlencode({
        "client_id": secretos.shopify_client_id(), "client_secret": secretos.shopify_api_secret(),
        "code": code, "expiring": "1",
    }).encode()
    req = urllib.request.Request(
        f"https://{dominio}/admin/oauth/access_token", data=cuerpo, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def _autorizar(event: dict, dominio: str, ahora: int) -> dict:
    q = urllib.parse.urlencode({
        "client_id": secretos.shopify_client_id(), "scope": SCOPES,
        "redirect_uri": f"{_api(event)}/auth/callback", "state": _state(dominio, ahora),
    })
    return _redirigir(f"https://{dominio}/admin/oauth/authorize?{q}")


def app(event: dict, ahora: int) -> dict:
    q = event.get("queryStringParameters") or {}
    dominio = (q.get("shop") or "").strip().lower()
    if not TIENDA.match(dominio):
        return html(200, _pagina("Instala Ya Quedó", INSTALAR))
    instalada = token_shopify.leer(_shop_id(dominio))[0] is not None
    if instalada and firma_shopify_valida(q, secretos.shopify_api_secret() or ""):
        return _redirigir(f"{_api(event)}/tienda/{sesion(_shop_id(dominio), ahora)}")
    return _autorizar(event, dominio, ahora)


def callback(event: dict, ahora: int) -> dict:
    q = event.get("queryStringParameters") or {}
    dominio = (q.get("shop") or "").strip().lower()
    if not TIENDA.match(dominio) or not firma_shopify_valida(q, secretos.shopify_api_secret() or ""):
        return html(400, _pagina("No pudimos instalar", "<p>La respuesta de Shopify no trae una firma válida.</p>"))
    if not _leer_state(q.get("state", ""), dominio, ahora):
        return html(400, _pagina("No pudimos instalar", "<p>El enlace venció o ya se usó. Vuelve a abrir la app "
                                                       "desde el admin de tu tienda.</p>"))
    try:
        r = _cambiar_code(dominio, q.get("code", ""))
    except Exception:
        log.exception("Shopify no cambió el code de %s", dominio)
        return html(502, _pagina("No pudimos instalar", "<p>Shopify no respondió. Intenta otra vez.</p>"))
    if not r.get("access_token"):
        return html(502, _pagina("No pudimos instalar", "<p>Shopify no entregó el permiso.</p>"))
    shop = _shop_id(dominio)
    token_shopify.guardar_oauth(shop, r, ahora)
    datos.asegurar_shop(shop, dominio)
    log.info("tienda instalada con OAuth: %s", shop)
    return _redirigir(f"{_api(event)}/tienda/{sesion(shop, ahora)}")


def tienda(event: dict, ruta: str, ahora: int) -> dict:
    valor = (event.get("pathParameters") or {}).get("sesion", "")
    shop = leer_sesion(valor, ahora)
    if not shop:
        return html(403, _pagina("Este enlace venció", "<p>Vuelve a abrir Ya Quedó desde el admin de tu tienda.</p>"))
    aviso = ""
    cobro = ""
    campos = urllib.parse.parse_qs(cuerpo_crudo(event).decode()) if ruta.startswith("POST") else {}
    if (campos.get("accion") or [""])[0] == "cobro":
        cobro = cobro_rapido(event, shop, campos, ahora)
    elif ruta.startswith("POST"):
        llave = (campos.get("pey_api_key") or [""])[0].strip()
        secreto = (campos.get("pey_webhook_secret") or [""])[0].strip()
        if not llave or not secreto.startswith("whsec_"):
            aviso = '<p class="mal">Pega la llave de pey y el secreto del webhook (empieza con <code>whsec_</code>).</p>'
        else:
            try:
                pey.transacciones(llave)      # solo lectura: confirma que pey acepta la llave
            except Exception:
                aviso = '<p class="mal">pey no aceptó esa llave. Revísala en tu portal de pey.</p>'
            else:
                secretos.guardar(f"shops/{shop}/pey_api_key", llave)
                secretos.guardar(f"shops/{shop}/pey_webhook_secret", secreto)
                log.info("llave de pey guardada para %s", shop)
                aviso = '<p class="bien">Listo. Guardamos tu llave de pey; no la volvemos a mostrar.</p>'
    con_llave = bool(secretos.pey_api_key(shop)) and bool(secretos.pey_webhook_secret(shop))
    webhook = f"{_api(event)}/webhooks/pey/{shop}"
    if con_llave:   # con pey conectado, el cobro rápido va arriba de la configuración
        aviso += COBRO_RAPIDO.format(accion=html_lib.escape(valor), resultado=cobro)
        aviso += lista_de_cobros(datos.cargos_de_tienda(shop), valor)
    cuerpo = ALTA.format(
        tienda=html_lib.escape(shop), webhook=html_lib.escape(webhook), aviso=aviso,
        estado_llave="Conectada" if con_llave else "Falta", clase_llave="bien" if con_llave else "mal",
        accion=html_lib.escape(valor),
    )
    return html(200, _pagina("Ya Quedó en tu tienda", cuerpo))


CENTRO = timezone(timedelta(hours=-6))   # hora del centro de México, sin horario de verano desde 2022
EN_LISTA = 20


def _estado_en_lista(c: dict) -> tuple[str, str]:
    """(texto, clase). Primero lo que la tienda tiene que atender."""
    dobles = len(c.get("pagosDuplicados") or ())
    if dobles:
        return (f"Pagado {dobles + 1} veces: devuelve {dobles}", "rev")
    if c.get("pagosPedidoCancelado"):
        return ("Pagado después de cancelar: devuélvelo", "rev")
    if c.get("pagosMontoDistinto"):
        return ("Monto distinto: revísalo", "rev")
    if c["status"] == "PAGADO":
        return ("Pagado", "ok")
    if c["status"] == "CANCELADO":
        return ("Cancelado", "gris")
    return ("Esperando el pago", "esp")


def _como_pago(c: dict) -> str:
    """Solo lo que sabemos: el id del pago coincide con un cobro que mandamos al celular, o no."""
    if c["status"] != "PAGADO":
        return ""
    via = "cobro al celular" if c.get("transactionId") in (c.get("pushIds") or ()) else "QR"
    return f"{via}, confirmado dos veces" if c.get("verificadoEnPey") else via


def lista_de_cobros(cargos: list[dict], sesion_firmada: str) -> str:
    """Los cobros de esta tienda, del más nuevo al más viejo. Sin datos del cliente."""
    if not cargos:
        return LISTA_VACIA
    e = html_lib.escape
    estados = [(c, *_estado_en_lista(c)) for c in sorted(cargos, key=lambda c: int(c.get("creado", 0)), reverse=True)]
    pagados = [c for c in cargos if c["status"] == "PAGADO"]
    total = sum((Decimal(str(c.get("amount", 0))) for c in pagados), Decimal("0.00"))
    filas = "".join(
        f'<tr><td><b>#{e(str(c.get("numeroPedido", "")))}</b><small>'
        f'{datetime.fromtimestamp(int(c.get("creado", 0)), tz=CENTRO).strftime("%d/%m %H:%M")}</small></td>'
        f'<td>${Decimal(str(c.get("amount", 0))):,.2f}</td>'
        f'<td><span class="est est--{clase}">{e(texto)}</span><small>{e(_como_pago(c))}</small></td></tr>'
        for c, texto, clase in estados[:EN_LISTA])
    return LISTA.format(
        total=f"{total:,.2f}", pagados=len(pagados),
        espera=sum(1 for _, _, clase in estados if clase == "esp"),
        revisar=sum(1 for _, _, clase in estados if clase == "rev"),
        filas=filas, accion=e(sesion_firmada),
        nota=f"Se muestran los {EN_LISTA} más recientes de {len(estados)}. " if len(estados) > EN_LISTA else "")


MONTO = re.compile(r"^\d{1,5}(\.\d{1,2})?$")
MONTO_MAXIMO = Decimal("8000")


def cobro_rapido(event: dict, shop: str, campos: dict, ahora: int) -> str:
    """Crea un pedido pendiente en Shopify y su cobro CoDi, y devuelve el link listo para mandar."""
    concepto = " ".join((campos.get("concepto") or [""])[0].split())[:60]
    texto = (campos.get("monto") or [""])[0].strip().replace(",", "")
    if not concepto or not MONTO.match(texto) or not (Decimal("0.01") <= Decimal(texto) <= MONTO_MAXIMO):
        return '<p class="mal">Escribe un concepto y un monto entre $0.01 y $8,000 MXN.</p>'
    monto = str(Decimal(texto).quantize(Decimal("0.01")))
    try:
        order_id, numero = sincronizar.crear_pedido(shop, concepto, monto)
        cargo = cargos.crear(shop, order_id, numero, monto, ahora=ahora)
    except Exception:
        log.exception("no se pudo crear el cobro rápido de %s", shop)
        return '<p class="mal">No pudimos crear el cobro. Intenta otra vez en un minuto.</p>'
    link = f"{_api(event)}/pagar/{firmar_token(cargo['chargeId'], secretos.llave_tokens())}"
    c = admin._compartir(cargo, link)
    e = html_lib.escape
    log.info("cobro rápido %s pedido %s de %s", cargo["chargeId"], numero, shop)
    return (f'<div class="listo"><p class="bien">Listo: pedido #{numero} por ${e(monto)} MXN, "{e(concepto)}".</p>'
            f'<p>Mándale este link a tu cliente. Cuando pague desde su banco, el pedido se marca pagado solo.</p>'
            f'<p><code>{e(link)}</code></p><p class="botones">'
            f'<a class="b" href="{e(c["whatsapp"])}" target="_blank" rel="noopener">Mandar por WhatsApp</a> '
            f'<a class="b b2" href="{e(c["correo"])}">Por correo</a> '
            f'<a class="b b2" href="{e(c["sms"])}">Por SMS</a> '
            f'<a class="b b2" href="{e(link)}" target="_blank" rel="noopener">Ver la página de pago</a></p></div>')


def handler(event: dict, ruta: str) -> dict:
    ahora = int(time.time())
    if ruta == "GET /app":
        return app(event, ahora)
    if ruta == "GET /auth/callback":
        return callback(event, ahora)
    return tienda(event, ruta, ahora)


def _pagina(titulo: str, cuerpo: str) -> str:
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{titulo} · Ya Quedó</title>
<meta name="referrer" content="no-referrer">
<style>
:root{{--v:#0B6B43;--v2:#E7F2EC;--t:#1D1A16;--g:#6B5E50;--l:#E6DCCB;--f:#F6F1E8}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--f);color:var(--t);line-height:1.55}}
.top{{background:var(--t);color:#fff;padding:14px 20px}}
.top div{{max-width:46rem;margin:0 auto;display:flex;align-items:center;gap:10px;font-weight:800;letter-spacing:-.01em}}
.top i{{width:28px;height:28px;border-radius:8px;background:var(--v);display:grid;place-items:center;font-style:normal;font-size:15px}}
main{{max-width:46rem;margin:0 auto;padding:28px 20px 56px}}
h1{{font-size:clamp(26px,4vw,34px);letter-spacing:-.02em;line-height:1.1;margin:.2em 0 .6em}}
h2{{font-size:20px;margin:0 0 .4em;letter-spacing:-.01em}}
.card{{background:#fff;border:1px solid var(--l);border-radius:16px;padding:20px 22px;margin:0 0 16px}}
.card--v{{border-color:var(--v);box-shadow:0 10px 30px -18px rgba(11,107,67,.55)}}
.sub{{color:var(--g);margin:.2em 0 1em}}
code{{background:var(--f);padding:.12rem .4rem;border-radius:6px;word-break:break-all;font-size:.92em}}
.mal{{color:#a1301b;font-weight:600}}.bien{{color:var(--v);font-weight:600}}
.chips{{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 18px}}
.chip{{background:#fff;border:1px solid var(--l);border-radius:999px;padding:5px 12px;font-size:14px}}
label{{display:block;font-weight:600;font-size:15px}}
input{{width:100%;font-size:1rem;padding:.7rem .8rem;margin:.3rem 0 .9rem;border:1px solid var(--l);border-radius:10px;font-weight:400}}
input:focus{{outline:2px solid var(--v);border-color:var(--v)}}
.fila{{display:grid;grid-template-columns:2fr 1fr;gap:12px}}
button{{font-size:1rem;font-weight:700;padding:.8rem 1.4rem;background:var(--v);color:#fff;border:0;border-radius:999px;cursor:pointer}}
button:hover{{background:#08573A}}
ol{{padding-left:1.2rem}}ol li{{margin:.45rem 0}}
.listo{{background:var(--v2);border-radius:12px;padding:.9rem 1rem;margin:1rem 0 0}}
.b{{display:inline-block;background:var(--v);color:#fff;border-radius:999px;padding:.6rem 1.1rem;text-decoration:none;font-weight:600;margin:.2rem .2rem .2rem 0}}
.b2{{background:#fff;color:var(--v);border:1px solid var(--v)}}
hr{{display:none}}
footer{{color:var(--g);font-size:14px;margin-top:24px}}footer a{{color:var(--g)}}
.nums{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:0 0 14px}}
.nums div{{background:var(--f);border-radius:12px;padding:10px 12px;font-size:13px;color:var(--g)}}
.nums b{{display:block;color:var(--t);font-size:20px;letter-spacing:-.01em}}
table{{width:100%;border-collapse:collapse;font-size:15px}}td,th{{text-align:left;padding:10px 6px;border-top:1px solid var(--l);vertical-align:top}}
th{{border:0;color:var(--g);font-size:13px;font-weight:600}}td small{{display:block;color:var(--g);font-size:13px}}
.est{{display:inline-block;border-radius:999px;padding:2px 10px;font-size:13px;font-weight:600;background:var(--f)}}
.est--ok{{background:var(--v2);color:var(--v)}}.est--esp{{background:#FFF4D6;color:#6B4A00}}.est--rev{{background:#FBE4DF;color:#a1301b}}
@media (max-width:560px){{.nums{{grid-template-columns:repeat(2,1fr)}}}}
@media (max-width:560px){{.fila{{grid-template-columns:1fr}}}}
</style></head><body>
<header class="top"><div><i>✓</i>Ya Quedó · cobros CoDi para Shopify</div></header>
<main><h1>{titulo}</h1>{cuerpo}
<footer><a href="/privacidad">Aviso de privacidad</a> · El dinero va directo del banco de tu cliente a tu cuenta; Ya Quedó nunca lo recibe ni lo guarda.</footer>
</main></body></html>"""


INSTALAR = """<p>Ya Quedó cobra tus pedidos de Shopify con CoDi a través de pey y los marca como pagados solos.</p>
<p>Para instalarla, ábrela desde el admin de tu tienda o con el enlace de instalación que te dio el equipo.</p>"""

COBRO_RAPIDO = """<section class="card card--v"><h2>Cobro rápido por WhatsApp</h2>
<p class="sub">¿Vendes por WhatsApp o Instagram? Escribe qué cobras y cuánto. Creamos el pedido en tu Shopify y te damos
un link de pago con CoDi para mandárselo a tu cliente. Sin carrito y sin pedirle capturas: cuando paga, el pedido se marca solo.</p>
<form method="post" action="{accion}" autocomplete="off" class="cobro">
<input type="hidden" name="accion" value="cobro">
<div class="fila"><label>Concepto<input name="concepto" maxlength="60" required placeholder="Rosca de Reyes mediana, apartado"></label>
<label>Monto en pesos<input name="monto" inputmode="decimal" required placeholder="350.00"></label></div>
<button>Crear link de pago</button></form>
{resultado}</section>
"""

LISTA_VACIA = """<section class="card"><h2>Tus cobros</h2>
<p class="sub">Todavía no hay cobros. Aquí verás cada pedido con CoDi: pagado, esperando o por revisar.</p></section>
"""

LISTA = """<section class="card"><h2>Tus cobros</h2>
<div class="nums"><div><b>${total}</b>cobrado, MXN</div><div><b>{pagados}</b>pagados</div>
<div><b>{espera}</b>en espera</div><div><b>{revisar}</b>por revisar</div></div>
<table><thead><tr><th>Pedido</th><th>Monto</th><th>Estado</th></tr></thead><tbody>{filas}</tbody></table>
<p class="sub">{nota}<a href="{accion}">Actualizar</a></p></section>
"""

ALTA = """<div class="chips"><span class="chip">Tienda: <b>{tienda}</b></span>
<span class="chip">Shopify: <span class="bien">Conectado</span></span>
<span class="chip">Llave de pey: <span class="{clase_llave}">{estado_llave}</span></span></div>
{aviso}
<section class="card"><h2>1. Conecta tu cuenta de pey</h2>
<p class="sub">Ya Quedó usa tu propia llave: el dinero va directo a tu cuenta y nosotros no lo tocamos. Revisamos la llave
con una consulta de solo lectura antes de guardarla y no la volvemos a mostrar.</p>
<form method="post" action="{accion}" autocomplete="off">
<label>Llave del API de pey<input name="pey_api_key" type="password" required></label>
<label>Secreto del webhook de pey (empieza con <code>whsec_</code>)<input name="pey_webhook_secret" type="password" required></label>
<button>Guardar</button></form></section>
<section class="card"><h2>2. Configura el webhook en pey</h2>
<p>En tu portal de pey, apunta el webhook de esa llave a:</p><p><code>{webhook}</code></p></section>
<section class="card"><h2>3. En tu tienda de Shopify</h2>
<ol><li>En Configuración, Pagos, crea un método de pago manual cuyo nombre incluya <b>CoDi</b>, por ejemplo
"Paga desde la app de tu banco (CoDi)".</li>
<li>En Configuración, Checkout, Personalizar, agrega el bloque "Pago desde la app de tu banco" en la página de Gracias
y en la de Estado del pedido.</li>
<li>Abre cualquier pedido y agrega el bloque "Cobro CoDi del pedido".</li></ol></section>"""
