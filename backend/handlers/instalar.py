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
    cuerpo = ALTA.format(
        tienda=html_lib.escape(shop), webhook=html_lib.escape(webhook), aviso=aviso,
        estado_llave="Conectada" if con_llave else "Falta", clase_llave="bien" if con_llave else "mal",
        accion=html_lib.escape(valor),
    )
    if con_llave:
        cuerpo = COBRO_RAPIDO.format(accion=html_lib.escape(valor), resultado=cobro) + cuerpo
    return html(200, _pagina("Ya Quedó en tu tienda", cuerpo))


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
<style>body{{font-family:system-ui,sans-serif;max-width:44rem;margin:2rem auto;padding:0 1rem;line-height:1.55;color:#1d1a16}}
h1{{font-size:1.6rem}}code{{background:#f3efe7;padding:.1rem .35rem;border-radius:4px;word-break:break-all}}
.mal{{color:#a1301b;font-weight:600}}.bien{{color:#0b6b43;font-weight:600}}
input{{width:100%;font-size:1rem;padding:.6rem;margin:.2rem 0 .8rem;box-sizing:border-box}}
button{{font-size:1rem;padding:.7rem 1.2rem;background:#0b6b43;color:#fff;border:0;border-radius:999px;cursor:pointer}}
ol li{{margin:.4rem 0}}.listo{{background:#eef7f1;border-radius:12px;padding:.8rem 1rem;margin:1rem 0}}
.b{{display:inline-block;background:#0b6b43;color:#fff;border-radius:999px;padding:.55rem 1rem;text-decoration:none;margin:.2rem 0}}
.b2{{background:#fff;color:#0b6b43;border:1px solid #0b6b43}}hr{{border:0;border-top:1px solid #e6dccb;margin:2rem 0}}</style></head><body><h1>{titulo}</h1>{cuerpo}
<p><small><a href="/privacidad">Aviso de privacidad</a></small></p></body></html>"""


INSTALAR = """<p>Ya Quedó cobra tus pedidos de Shopify con CoDi a través de pey y los marca como pagados solos.</p>
<p>Para instalarla, ábrela desde el admin de tu tienda o con el enlace de instalación que te dio el equipo.</p>"""

COBRO_RAPIDO = """<h2>Cobro rápido por WhatsApp</h2>
<p>¿Vendes por WhatsApp o Instagram? Escribe qué cobras y cuánto. Creamos el pedido en tu Shopify y te damos
un link de pago con CoDi para mandárselo a tu cliente. Sin carrito y sin pedirle capturas.</p>
<form method="post" action="{accion}" autocomplete="off" class="cobro">
<input type="hidden" name="accion" value="cobro">
<label>Concepto<input name="concepto" maxlength="60" required placeholder="Rosca de Reyes mediana, apartado"></label>
<label>Monto en pesos<input name="monto" inputmode="decimal" required placeholder="350.00"></label>
<button>Crear link de pago</button></form>
{resultado}
<hr>
"""

ALTA = """<p>Tienda: <b>{tienda}</b>. Permiso de Shopify: <span class="bien">Conectado</span>.
Llave de pey: <span class="{clase_llave}">{estado_llave}</span>.</p>
{aviso}
<h2>1. Conecta tu cuenta de pey</h2>
<p>Ya Quedó usa tu propia llave: el dinero va directo a tu cuenta y nosotros no lo tocamos.</p>
<form method="post" action="{accion}" autocomplete="off">
<label>Llave del API de pey<input name="pey_api_key" type="password" required></label>
<label>Secreto del webhook de pey (empieza con <code>whsec_</code>)<input name="pey_webhook_secret" type="password" required></label>
<button>Guardar</button></form>
<h2>2. Configura el webhook en pey</h2>
<p>En tu portal de pey, apunta el webhook de esa llave a:</p><p><code>{webhook}</code></p>
<h2>3. En tu tienda de Shopify</h2>
<ol><li>En Configuración, Pagos, crea un método de pago manual cuyo nombre incluya <b>CoDi</b>, por ejemplo
"Paga desde la app de tu banco (CoDi)".</li>
<li>En Configuración, Checkout, Personalizar, agrega el bloque "Pago desde la app de tu banco" en la página de Gracias
y en la de Estado del pedido.</li>
<li>Abre cualquier pedido y agrega el bloque "Cobro CoDi del pedido".</li></ol>"""
