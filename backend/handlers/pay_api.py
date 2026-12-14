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

from yaquedo import cargos, datos, secretos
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
    }
    if estado == "PENDIENTE":
        vista["qrString"] = cargo["qrString"]
        vista["qrSvg"] = segno.make(cargo["qrString"], error="m").svg_data_uri(scale=6, border=2)
    return vista


def handler(event, context):
    ruta = event.get("routeKey", "")
    token = (event.get("pathParameters") or {}).get("token", "")

    if ruta == "GET /privacidad":
        return html(200, PRIVACIDAD)

    if ruta == "GET /charges/por-pedido/{orderGid}":
        cargo = _cargo_por_pedido(event)
        if not cargo:
            return respuesta(404, {"error": "cobro no encontrado"})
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
        return respuesta(200, _vista(cargo))

    if ruta == "GET /pagar/{token}":
        return html(200, PAGINA.replace("__TOKEN__", html_lib.escape(token)))

    if ruta == "POST /charges/{token}/renew":
        if _estado(cargo, int(time.time())) != "VENCIDO":
            return respuesta(409, {"error": "el cobro no está vencido"})
        return respuesta(200, _vista(cargos.renovar(cargo)))

    if ruta == "POST /charges/{token}/push":
        try:
            telefono = re.sub(r"\D", "", json.loads(event.get("body") or "{}").get("telefono", ""))
        except ValueError:
            telefono = ""
        if len(telefono) != 10:
            return respuesta(400, {"error": "el celular debe tener 10 dígitos"})
        if _estado(cargo, int(time.time())) != "PENDIENTE":
            return respuesta(409, {"error": "el cobro ya no está pendiente"})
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
small{color:#666}
</style></head><body>
<h1>Paga desde la app de tu banco (CoDi)</h1>
<div id="pedido"></div><div class="monto" id="monto"></div>
<div id="qr"></div>
<div class="estado" id="estado">Cargando…</div>
<form id="push" hidden><p>¿Estás en tu celular? Te mandamos el cobro a la app de tu banco:</p>
<input id="tel" inputmode="numeric" maxlength="10" placeholder="10 dígitos" autocomplete="tel-national">
<button>Enviar cobro</button><p><small>Uso tu número solo para este cobro. <a href="../privacidad">Aviso de privacidad</a></small></p></form>
<button id="renovar" hidden>Generar un QR nuevo</button>
<script>
const T="__TOKEN__",B="../charges/"+encodeURIComponent(T);
const $=id=>document.getElementById(id);
async function cargar(){
  const r=await fetch(B,{cache:"no-store"}); if(!r.ok){$("estado").textContent="No encontramos este cobro.";return;}
  const c=await r.json(); pintar(c); if(c.estado!=="PAGADO") setTimeout(cargar,3000);
}
function pintar(c){
  $("pedido").textContent=c.pedido?("Pedido "+c.pedido):""; $("monto").textContent="$"+c.monto+" MXN";
  const pagado=c.estado==="PAGADO", pend=c.estado==="PENDIENTE";
  $("qr").innerHTML=pend&&c.qrSvg?'<img alt="Código QR de CoDi" src="'+c.qrSvg+'">':"";
  $("push").hidden=!pend; $("renovar").hidden=c.estado!=="VENCIDO";
  const e=$("estado"); e.className="estado"+(pagado?" pagado":"");
  e.textContent=pagado?"¡Pagado! Ya quedó.":pend?"Escanea con la app de tu banco. Esperando tu pago…":
    c.estado==="VENCIDO"?"El QR venció. Genera uno nuevo.":"Revisando tu pago…";
}
$("push").onsubmit=async ev=>{ev.preventDefault();
  const r=await fetch(B+"/push",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({telefono:$("tel").value})});
  const j=await r.json(); $("estado").textContent=r.ok?"Listo: abre la app de tu banco para aceptar el cobro.":j.error;};
$("renovar").onclick=async()=>{const r=await fetch(B+"/renew",{method:"POST"}); if(r.ok) pintar(await r.json());};
cargar();
</script></body></html>"""
