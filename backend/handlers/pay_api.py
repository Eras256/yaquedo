"""API pública del cobro, por token firmado (nunca por id de pedido):
GET /charges/{token}, POST /charges/{token}/push, POST /charges/{token}/renew,
GET /pagar/{token} (página de pago, plan B sin network_access) y GET /privacidad.

En la página de "Gracias" el pedido aún no existe y la extensión no ve el metafield con el token:
GET /charges/por-pedido/{orderGid}?c=<número de confirmación>&t=<tienda>.myshopify.com devuelve la vista
y el token solo si el número de confirmación coincide. GET /pagar/por-pedido/{orderGid} hace lo mismo
para el plan B y redirige a /pagar/{token}."""

import hmac
import html as html_lib
import json
import logging
import re
import time

import segno

from yaquedo import admin, cargos, datos, id_token, rescate, secretos
from yaquedo.firmas import FirmaInvalida, firmar_token, leer_token
from yaquedo.http import html, respuesta
from yaquedo.pey import ErrorPey

log = logging.getLogger()
log.setLevel(logging.INFO)


def _cargo(token: str) -> dict | None:
    try:
        charge_id = leer_token(token, secretos.llave_tokens())
    except FirmaInvalida:
        return None
    return datos.obtener_cargo(charge_id)


def _cargo_por_pedido(event: dict) -> dict | None:
    """Solo con el número de confirmación correcto: nadie saca el QR de otro pedido adivinando ids."""
    order_id = ((event.get("pathParameters") or {}).get("orderGid") or "").rstrip("/").rsplit("/", 1)[-1]
    q = event.get("queryStringParameters") or {}
    confirmacion = (q.get("c") or "").strip().upper()
    dominio = (q.get("t") or "").strip().lower()
    if not order_id.isdigit() or not confirmacion or not dominio.endswith(".myshopify.com"):
        return None
    cargo = datos.cargo_por_pedido(dominio.removesuffix(".myshopify.com"), order_id)
    guardado = (cargo or {}).get("confirmationNumber", "")
    if not guardado or not hmac.compare_digest(guardado, confirmacion):
        return None
    return cargo


ESPERA_CONSULTA = 20     # segundos antes de preguntarle a pey, y entre consultas
PUSH_CADA = 60
PUSH_MAXIMO = 3
RENOVACIONES_MAXIMO = 10


def _verificar_con_pey(cargo: dict, ahora: int, cada: int = ESPERA_CONSULTA) -> dict:
    """Si el webhook se perdió o tarda, el cliente no espera al barrido: mientras su página
    consulta el cobro, le preguntamos a pey por sus QR y cobros al celular (como mucho cada 20 s)."""
    if cargo["status"] not in ("PENDIENTE", "VENCIDO", "CANCELADO") or ahora - int(cargo.get("creado", 0)) < ESPERA_CONSULTA:
        return cargo
    if not datos.reservar_consulta(cargo["chargeId"], ahora, cada):
        return cargo
    api_key = secretos.pey_api_key(cargo["shop"])
    if not api_key:
        return cargo
    try:
        payloads = rescate.del_cobro(cargo, api_key)
    except Exception:
        log.exception("no se pudo consultar a pey el cobro %s", cargo["chargeId"])
        return cargo
    from handlers.pey_webhook import procesar
    for payload in payloads:
        r = procesar(cargo["shop"], payload, origen="consulta")
        log.info("consulta en vivo %s transacción %s -> %s", cargo["chargeId"], payload["data"]["transactionId"], r.value)
    return datos.obtener_cargo(cargo["chargeId"]) if payloads else cargo


def _estado(cargo: dict, ahora: int) -> str:
    if cargo["status"] == "PENDIENTE" and ahora >= int(cargo["expiresAt"]):
        return "VENCIDO"
    return cargo["status"]


def _vista(cargo: dict) -> dict:
    estado = _estado(cargo, int(time.time()))
    vista = {
        "estado": estado,
        "monto": str(cargo["amount"]),
        "pedido": cargo.get("numeroPedido"),
        "expiraEn": max(0, int(cargo["expiresAt"]) - int(time.time())),
        "pagosDobles": len(cargo.get("pagosDuplicados") or ()),
        "renovacionesRestantes": max(0, RENOVACIONES_MAXIMO - int(cargo.get("renovaciones", 0))),
    }
    if estado == "PENDIENTE":
        vista["qrString"] = cargo["qrString"]
        vista["qrSvg"] = segno.make(cargo["qrString"], error="m").svg_data_uri(scale=6, border=2)
    return vista


def _admin(event: dict, ruta: str) -> dict:
    """Bloque del pedido en el admin. Shopify manda solo un ID token en cada fetch."""
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    try:
        shop = id_token.verificar(headers.get("authorization", ""), secretos.shopify_api_secret(),
                                  secretos.shopify_client_id(), int(time.time()))
    except id_token.TokenInvalido as e:
        log.warning("ID token rechazado: %s", e)
        return respuesta(401, {"error": "sesión de Shopify inválida"})
    dominio = (event.get("requestContext") or {}).get("domainName", "")
    api_url = f"https://{dominio}" if dominio else ""
    if ruta == "POST /admin/export":
        return respuesta(200, {"url": f"{api_url}/admin/export/{admin.enlace_csv(shop, secretos.llave_tokens(), int(time.time()))}"})
    order_id = ((event.get("pathParameters") or {}).get("orderId") or "").rsplit("/", 1)[-1]
    cargo = datos.cargo_por_pedido(shop, order_id) if order_id.isdigit() else None
    if not cargo:
        return respuesta(404, {"error": "este pedido no tiene un cobro de Ya Quedó"})
    if ruta.startswith("POST"):
        cargo = _verificar_con_pey(cargo, int(time.time()), cada=5)
    from yaquedo import metricas
    ahorro = metricas.ahorro_de_tienda(datos.cargos_de_tienda(shop), int(time.time()))
    return respuesta(200, admin.vista(cargo, api_url, ahorro))


def handler(event, context):
    ruta = event.get("routeKey", "")
    token = (event.get("pathParameters") or {}).get("token", "")

    if ruta in ("GET /admin/orders/{orderId}", "POST /admin/orders/{orderId}/verify", "POST /admin/export"):
        return _admin(event, ruta)

    if ruta == "GET /admin/export/{firma}":
        shop = admin.leer_enlace_csv((event.get("pathParameters") or {}).get("firma", ""), secretos.llave_tokens(),
                                     int(time.time()))
        if not shop:
            return respuesta(404, {"error": "el enlace venció; descárgalo otra vez desde el pedido"})
        return {"statusCode": 200, "body": admin.csv_de_pagos(datos.cargos_de_tienda(shop)), "headers": {
            "Content-Type": "text/csv; charset=utf-8", "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="pagos-codi-{shop}.csv"'}}

    if ruta in ("GET /estado", "GET /estado.json"):
        from handlers import estado
        return estado.handler(ruta)

    if ruta in ("GET /app", "GET /auth/callback", "GET /tienda/{sesion}", "POST /tienda/{sesion}"):
        from handlers import instalar
        return instalar.handler(event, ruta)

    if ruta == "GET /privacidad":
        return html(200, PRIVACIDAD)

    if ruta == "GET /charges/por-pedido/{orderGid}":
        cargo = _cargo_por_pedido(event)
        if not cargo:
            return respuesta(404, {"error": "cobro no encontrado"})
        cargo = _verificar_con_pey(cargo, int(time.time()))
        return respuesta(200, _vista(cargo) | {"token": firmar_token(cargo["chargeId"], secretos.llave_tokens())})

    if ruta == "GET /pagar/por-pedido/{orderGid}":
        cargo = _cargo_por_pedido(event)
        if not cargo:
            return html(200, PREPARANDO)
        token = firmar_token(cargo["chargeId"], secretos.llave_tokens())
        return {"statusCode": 302, "headers": {"Location": f"../../pagar/{token}", "Cache-Control": "no-store"},
                "body": ""}

    cargo = _cargo(token)
    if not cargo:
        return respuesta(404, {"error": "cobro no encontrado"})

    if ruta == "GET /charges/{token}":
        return respuesta(200, _vista(_verificar_con_pey(cargo, int(time.time()))))

    if ruta == "GET /pagar/{token}":
        return html(200, PAGINA.replace("__TOKEN__", html_lib.escape(token)))

    if ruta == "POST /charges/{token}/renew":
        # Antes de dar un QR nuevo, confirmamos con pey que el anterior no se pagó.
        cargo = _verificar_con_pey(cargo, int(time.time()), cada=5)
        if cargo["status"] == "PAGADO":
            return respuesta(200, _vista(cargo))
        if _estado(cargo, int(time.time())) != "VENCIDO":
            return respuesta(409, {"error": "el cobro no está vencido"})
        if int(cargo.get("renovaciones", 0)) >= RENOVACIONES_MAXIMO:
            return respuesta(429, {"error": "Este cobro ya generó demasiados códigos. Escríbele a la tienda."})
        return respuesta(200, _vista(cargos.renovar(cargo)))

    if ruta == "POST /charges/{token}/push":
        try:
            telefono = re.sub(r"\D", "", json.loads(event.get("body") or "{}").get("telefono", ""))
        except ValueError:
            telefono = ""
        if len(telefono) != 10:
            return respuesta(400, {"error": "el celular debe tener 10 dígitos"})
        ahora = int(time.time())
        if _estado(cargo, ahora) != "PENDIENTE":
            return respuesta(409, {"error": "el cobro ya no está pendiente"})
        if not datos.reservar_push(cargo["chargeId"], ahora, PUSH_CADA, PUSH_MAXIMO):
            return respuesta(429, {"error": "Ya te mandamos el cobro. Revisa la app de tu banco o espera un minuto."})
        try:
            cargos.push(cargo, telefono)
        except ErrorPey as e:
            log.warning("push rechazado por pey: %s", e)
            return respuesta(502, {"error": "no se pudo enviar el cobro a tu banco"})
        return respuesta(200, {"enviado": True})

    return respuesta(404, {"error": "ruta desconocida"})


PRIVACIDAD = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Aviso de privacidad · Ya Quedó</title>
<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem;line-height:1.5}</style>
</head><body><h1>Aviso de privacidad</h1>
<p><strong>Ya Quedó</strong> procesa cobros CoDi para la tienda donde hiciste tu pedido.</p>
<p><strong>Qué datos usamos:</strong> el número y el monto de tu pedido, y, si pides el cobro a tu celular,
tu número de 10 dígitos.</p>
<p><strong>Para qué:</strong> solo para generar el cobro y avisarle a la tienda que ya pagaste.</p>
<p><strong>Cuánto tiempo:</strong> tu número de celular se envía a pey para mandar el cobro a la app de tu
banco y no lo guardamos. El registro del cobro (pedido, monto, estado) se conserva mientras la tienda use la app.</p>
<p>Para ejercer tus derechos ARCO, escribe a la tienda donde compraste.</p>
</body></html>"""

PREPARANDO = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="2">
<title>Preparando tu cobro</title>
<style>body{font-family:system-ui,sans-serif;max-width:26rem;margin:3rem auto;padding:0 1rem;text-align:center}</style>
</head><body><h1>Preparando tu cobro…</h1><p>Esta página se actualiza sola en unos segundos.</p>
<p><small>Si después de un minuto no aparece, revisa el correo de confirmación de tu pedido.</small></p>
</body></html>"""

PAGINA = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Paga desde la app de tu banco</title>
<style>
body{font-family:system-ui,sans-serif;max-width:26rem;margin:0 auto;padding:1.5rem 1rem;color:#1a1a1a;text-align:center}
h1{font-size:1.3rem}.monto{font-size:2rem;font-weight:700;margin:.25rem 0}
img{width:16rem;height:16rem;image-rendering:pixelated}
.estado{padding:.75rem;border-radius:.5rem;background:#f2f2f2;margin:1rem 0}
.pagado{background:#e3f6e8;color:#0d5b25;font-size:1.3rem;font-weight:700}
input{font-size:1.1rem;padding:.6rem;width:11rem}button{font-size:1rem;padding:.65rem 1rem;margin:.25rem;cursor:pointer}
small{color:#666}.aviso{background:#fff4d6;color:#6b4a00;padding:.8rem;border-radius:8px;margin:1rem 0}
</style></head><body>
<h1>Paga desde la app de tu banco (CoDi)</h1>
<div id="pedido"></div><div class="monto" id="monto"></div>
<div id="qr"></div>
<div class="estado" id="estado">Cargando…</div>
<div class="aviso" id="dobles" hidden></div>
<form id="push" hidden><p>Escribe tu celular y el cobro te llega a la app de tu banco:</p>
<input id="tel" inputmode="numeric" maxlength="10" placeholder="10 dígitos" autocomplete="tel-national">
<button>Enviar cobro</button><p><small>Uso tu número solo para este cobro. <a href="../privacidad">Aviso de privacidad</a></small></p></form>
<button id="renovar" hidden>Generar un QR nuevo</button>
<script>
const T="__TOKEN__",B="../charges/"+encodeURIComponent(T);
const $=id=>document.getElementById(id);
let c0=null,vence=0,autos=0,pushHecho=false;
function reloj(){
  if(!c0||c0.estado!=="PENDIENTE") return;
  const s=Math.max(0,Math.round((vence-Date.now())/1000));
  $("estado").textContent=(pushHecho?"Acepta el cobro en la app de tu banco. No escanees también el QR. ":"Escanea con la app de tu banco. ")+
    "Este código vence en "+Math.floor(s/60)+":"+String(s%60).padStart(2,"0")+".";
}
setInterval(reloj,1000);
// En un celular no puedes escanear tu propia pantalla: primero el cobro a la app del banco y luego el QR.
if(matchMedia("(pointer:coarse)").matches) $("qr").before($("push"));
async function renovar(){const r=await fetch(B+"/renew",{method:"POST"}); if(r.ok) pintar(await r.json());}
async function cargar(){
  const r=await fetch(B,{cache:"no-store"}); if(!r.ok){$("estado").textContent="No encontramos este cobro.";return;}
  const c=await r.json(); pintar(c); if(c.estado!=="PAGADO") setTimeout(cargar,3000);
}
function pintar(c){
  $("pedido").textContent=c.pedido?("Pedido "+c.pedido):""; $("monto").textContent="$"+c.monto+" MXN";
  const pagado=c.estado==="PAGADO", pend=c.estado==="PENDIENTE"; c0=c; vence=Date.now()+c.expiraEn*1000;
  $("dobles").hidden=!c.pagosDobles;
  $("dobles").textContent=c.pagosDobles?"Recibimos "+(c.pagosDobles+1)+" pagos por este pedido. No pagues otra vez: la tienda ya lo sabe y te devolverá lo que pagaste de más.":"";
  $("qr").innerHTML=pend&&c.qrSvg?'<img alt="Código QR de CoDi" src="'+c.qrSvg+'">':"";
  const vencido=c.estado==="VENCIDO";
  if(vencido&&autos<3&&c.renovacionesRestantes>0){autos++; renovar(); return;}
  $("push").hidden=!pend||pushHecho; $("renovar").hidden=!vencido||!c.renovacionesRestantes;
  const e=$("estado"); e.className="estado"+(pagado?" pagado":"");
  e.textContent=pagado?"¡Pagado! Ya quedó.":pend?"":
    vencido?(c.renovacionesRestantes?"El QR venció. Genera uno nuevo.":"Este cobro ya no puede generar más códigos. Escríbele a la tienda."):
    c.estado==="CANCELADO"?"Este pedido se canceló. No pagues: si ya pagaste, la tienda te devolverá tu dinero.":"Revisando tu pago…";
  if(pend) reloj();
}
$("push").onsubmit=async ev=>{ev.preventDefault();
  const r=await fetch(B+"/push",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({telefono:$("tel").value})});
  const j=await r.json(); if(r.ok){pushHecho=true; $("push").hidden=true; reloj();} else $("estado").textContent=j.error;};
$("renovar").onclick=renovar;
cargar();
</script></body></html>"""
