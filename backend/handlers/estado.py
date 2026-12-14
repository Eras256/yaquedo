"""GET /estado y /estado.json: números en vivo de Ya Quedó, públicos y sin datos de nadie."""

import html as html_lib
import json

from yaquedo import datos, metricas

CACHE = "public, max-age=30"


_cache: dict = {"hasta": 0.0, "r": None}


def _json() -> dict:
    """Un scan cada 30 s como mucho, aunque muchas personas abran la página."""
    import time
    if _cache["r"] is None or time.time() >= _cache["hasta"]:
        _cache["r"] = metricas.resumen(datos.todos_los_cargos(), datos.tiendas())
        _cache["hasta"] = time.time() + 30
    return _cache["r"]


def _tiempo(s: int | None) -> str:
    if s is None:
        return "sin datos todavía"
    return f"{s} s" if s < 120 else f"{s // 60} min {s % 60} s"


def _tarjeta(valor: str, titulo: str, nota: str) -> str:
    return (f'<li><b>{html_lib.escape(valor)}</b><span>{html_lib.escape(titulo)}</span>'
            f'<small>{html_lib.escape(nota)}</small></li>')


def pagina(r: dict) -> str:
    t = r["tarifaDeReferencia"]
    tarjetas = "".join([
        _tarjeta(str(r["pedidosPagadosConCodi"]), "pedidos pagados con CoDi",
                 "Cada uno, un pago real desde la app de un banco, confirmado por pey."),
        _tarjeta(_tiempo(r["medianaSegundosDelBancoAlPedidoPagado"]), "del banco al pedido pagado",
                 f"Mediana entre la hora de pago que reporta pey y el momento en que lo registramos "
                 f"({r['conAvisoDelBancoMedido']} pagos medidos)."),
        _tarjeta(_tiempo(r["medianaSegundosDelQrAlPago"]), "del QR en pantalla al pago",
                 "Mediana: lo que tarda una persona en abrir su banco, escanear y confirmar."),
        _tarjeta(str(r["confirmadosEnPeyConConsultaPropia"]), "pagos confirmados dos veces",
                 "Además del aviso firmado, le preguntamos a pey por la transacción antes de marcar el pedido."),
        _tarjeta(str(r["rescatadosSinAviso"]), "pagos rescatados sin aviso",
                 "El aviso de pey no llegó a tiempo y los encontramos consultando a pey."),
        _tarjeta(str(r["pagosDoblesDetectados"]), "pagos dobles detectados",
                 "Se avisan al cliente y a la tienda con banco y clave de rastreo para devolverlos."),
        _tarjeta(f"${r['comisionDeTarjetaNoPagadaMxn']}", "de comisión de tarjeta que no se pagó",
                 f"Con la tarifa {t['texto']}, leída en {t['fuente']} el {t['leida']}. pey hoy no cobra comisión por cobro (pey.mx/codi)."),
        _tarjeta(str(r["tiendasConectadas"]), "tiendas conectadas", "Cada una con su propia cuenta de pey."),
    ])
    ultimo = html_lib.escape(r["ultimoPago"] or "todavía no hay pagos")
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Estado en vivo · Ya Quedó</title>
<meta http-equiv="refresh" content="60">
<style>
body{{margin:0;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#F6F1E8;color:#1D1A16}}
main{{max-width:1080px;margin:0 auto;padding:48px 20px 64px}}
.k{{text-transform:uppercase;letter-spacing:.18em;font-size:12px;font-weight:700;color:#0B6B43;margin:0}}
h1{{font-size:clamp(30px,4vw,46px);letter-spacing:-.02em;line-height:1.08;margin:.25em 0 .3em}}
.lead{{font-size:18px;color:#4A4036;max-width:40em;margin:0 0 28px}}
ul{{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(4,1fr);gap:14px}}
li{{background:#fff;border:1px solid #E6DCCB;border-radius:16px;padding:20px;display:flex;flex-direction:column;gap:6px}}
li b{{font-size:30px;letter-spacing:-.02em;color:#0B6B43}}
li span{{font-weight:600}}li small{{color:#6B5E50;line-height:1.45}}
.pie{{margin-top:28px;color:#4A4036;font-size:15px;line-height:1.6;max-width:52em}}
.pie a{{color:#0B6B43}}
@media (max-width:900px){{ul{{grid-template-columns:1fr 1fr}}}}
@media (max-width:520px){{ul{{grid-template-columns:1fr}}}}
</style></head><body><main>
<p class="k">Ya Quedó · estado en vivo</p>
<h1>Pagos CoDi reales, medidos en vivo</h1>
<p class="lead">Estos números salen en este momento de la base de datos de Ya Quedó. No hay datos de clientes, tiendas ni pedidos. Último pago: {ultimo}.</p>
<ul>{tarjetas}</ul>
<p class="pie">Incluyen los pagos de prueba del equipo y de quien pruebe las tiendas de demostración: todos de $0.01 MXN, con dinero real. Los tiempos y los conteos de verificación y rescate cuentan solo los pagos registrados desde que guardamos ese dato. Los mismos números en JSON: <a href="/estado.json">/estado.json</a>. Código: <a href="https://github.com/yaquedo-mx/yaquedo">github.com/yaquedo-mx/yaquedo</a>.</p>
</main></body></html>"""


def handler(ruta: str) -> dict:
    r = _json()
    if ruta.endswith(".json"):
        return {"statusCode": 200, "body": json.dumps(r, ensure_ascii=False),
                "headers": {"Content-Type": "application/json; charset=utf-8", "Cache-Control": CACHE,
                            "Access-Control-Allow-Origin": "*"}}
    resp = {"statusCode": 200, "body": pagina(r),
            "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": CACHE}}
    return resp
