"""Lo que ve la tienda en el bloque del pedido, en el admin de Shopify.

Los datos para devolver un pago doble (monto, banco, últimos 4 de la CLABE, clave de rastreo)
se leen de pey en cada consulta y no se guardan en nuestra base."""

import base64
import csv
import hashlib
import hmac
import io
import logging
import urllib.parse

from yaquedo import metricas, pey, secretos
from yaquedo.firmas import firmar_token

log = logging.getLogger()

# Código SPEI de Banxico (bankCode de pey, p. ej. 40002) -> nombre corto.
BANCOS = {
    "002": "Banamex", "012": "BBVA", "014": "Santander", "021": "HSBC", "030": "Bajío",
    "036": "Inbursa", "044": "Scotiabank", "058": "Banregio", "072": "Banorte", "127": "Azteca",
    "130": "Compartamos", "137": "BanCoppel", "638": "Nu", "646": "STP", "699": "Fondeadora",
    "722": "Mercado Pago", "728": "Spin by OXXO",
}


def _banco(codigo) -> str:
    c = str(codigo or "")
    return BANCOS.get(c[-3:], f"Banco {c}" if c else "Banco no informado")


def _pago(api_key: str, transaction_id: str) -> dict:
    """Un pago de pey, solo con lo que la tienda necesita para identificarlo o devolverlo."""
    if not transaction_id or transaction_id == "sin-id":
        return {"disponible": False}
    try:
        tx = pey.consultar_transaccion(api_key, transaction_id)
    except Exception:
        log.exception("no se pudo leer en pey la transacción de un pago")
        return {"disponible": False}
    m = tx.get("metadata") or {}
    clabe = str(m.get("clabe") or "")
    return {
        "disponible": True,
        "monto": (tx.get("amountBreakdown") or {}).get("base", tx.get("amount")),
        "fecha": tx.get("datePaid"),
        "banco": _banco(m.get("bankCode")),
        "cuenta": f"•••• {clabe[-4:]}" if len(clabe) >= 4 else None,
        "claveRastreo": m.get("trackingKey"),
    }


def _compartir(cargo: dict, link: str) -> dict:
    """Mensaje listo para que la tienda mande el link por el canal que use con su cliente.
    No guardamos el celular ni el correo del cliente: la tienda los elige en su propia app."""
    pedido = f" #{cargo['numeroPedido']}" if cargo.get("numeroPedido") else ""
    texto = (f"Hola. Para terminar tu pedido{pedido} de ${cargo['amount']} MXN, págalo con CoDi desde la app "
             f"de tu banco aquí: {link}")
    q = urllib.parse.quote
    return {
        "texto": texto,
        "whatsapp": f"https://wa.me/?text={q(texto)}",
        "correo": f"mailto:?subject={q(f'Tu pedido{pedido}: paga con CoDi')}&body={q(texto)}",
        "sms": f"sms:?&body={q(texto)}",
    }


ORIGENES = {
    "webhook": "Aviso firmado de pey",
    "consulta": "Lo encontramos consultando a pey mientras el cliente esperaba (el aviso no había llegado)",
    "barrido": "Lo encontramos en el barrido de pey cada 5 minutos (el aviso no llegó)",
}


def verificacion(cargo: dict) -> dict | None:
    """Cómo supimos del pago. Nunca por una captura de pantalla del cliente."""
    if cargo["status"] != "PAGADO":
        return None
    origen = cargo.get("origen")
    return {
        "origen": origen,
        "como": ORIGENES.get(origen, "Aviso de pey (pago anterior a este registro)"),
        "confirmadoEnPey": bool(cargo.get("verificadoEnPey")),
    }


def vista(cargo: dict, api_url: str, ahorro: dict | None = None) -> dict:
    api_key = secretos.pey_api_key(cargo["shop"])
    dobles = sorted(cargo.get("pagosDuplicados") or ())
    distintos = sorted(cargo.get("pagosMontoDistinto") or ())
    cancelados = sorted(cargo.get("pagosPedidoCancelado") or ())
    token = firmar_token(cargo["chargeId"], secretos.llave_tokens())
    link = f"{api_url}/pagar/{token}" if cargo["status"] in ("PENDIENTE", "VENCIDO") else None
    principal = _pago(api_key, cargo.get("transactionId")) if api_key and cargo.get("transactionId") else None
    return {
        "estado": cargo["status"],
        "monto": str(cargo["amount"]),
        "pedido": cargo.get("numeroPedido"),
        "pagadoEl": cargo.get("datePaid"),
        "claveRastreo": cargo.get("trackingKey"),
        "qrGenerados": len(cargo.get("codiQrIds") or ()),
        "cobrosAlCelular": len(cargo.get("pushIds") or ()),
        "pagosDobles": [_pago(api_key, t) for t in dobles] if api_key else [],
        "pagosMontoDistinto": [_pago(api_key, t) for t in distintos] if api_key else [],
        "pagosPedidoCancelado": [_pago(api_key, t) for t in cancelados] if api_key else [],
        "pedidoCancelado": bool(cargo.get("pedidoCancelado")),
        "sinPagoDesde": cargo.get("sinPago"),
        "pago": principal,
        "linkDePago": link,
        "compartir": _compartir(cargo, link) if link else None,
        "verificacion": verificacion(cargo),
        "comisionTarjetaNoPagada": str(metricas.comision_tarjeta(cargo["amount"])) if cargo["status"] == "PAGADO" else None,
        "ahorro": ahorro,
    }


# CSV de contabilidad ---------------------------------------------------------
# El bloque pide el enlace con su ID token (POST /admin/export) y lo abre: el enlace dura 5 minutos
# y está firmado con la llave de tokens, así que no hace falta sesión para descargarlo.

VIGENCIA_CSV = 300


def _firma_csv(shop: str, vence: int, llave: str) -> str:
    d = hmac.new(llave.encode(), f"csv:{shop}:{vence}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(d).decode().rstrip("=")[:32]


def enlace_csv(shop: str, llave: str, ahora: int) -> str:
    vence = ahora + VIGENCIA_CSV
    return f"{shop}.{vence}.{_firma_csv(shop, vence, llave)}"


def leer_enlace_csv(valor: str, llave: str, ahora: int) -> str | None:
    shop, _, resto = (valor or "").partition(".")
    vence, _, firma = resto.partition(".")
    if not shop or not vence.isdigit() or int(vence) < ahora:
        return None
    return shop if hmac.compare_digest(firma, _firma_csv(shop, int(vence), llave)) else None


COLUMNAS = ["pedido", "monto_mxn", "estado", "pagado_el", "clave_de_rastreo", "id_transaccion_pey",
            "pagos_dobles", "pagos_monto_distinto", "pagos_a_pedido_cancelado", "qr_generados", "cobros_al_celular",
            "creado", "como_supimos_del_pago", "confirmado_en_pey", "comision_tarjeta_no_pagada_mxn"]


def csv_de_pagos(cargos: list[dict]) -> str:
    """Una fila por cobro CoDi, para cuadrar con el estado de cuenta. Sin datos del cliente."""
    from datetime import datetime, timezone
    salida = io.StringIO()
    w = csv.writer(salida)
    w.writerow(COLUMNAS)
    for c in sorted(cargos, key=lambda c: int(c.get("creado", 0)), reverse=True):
        w.writerow([
            c.get("numeroPedido", ""), str(c.get("amount", "")), c.get("status", ""), c.get("datePaid") or "",
            c.get("trackingKey") or "", c.get("transactionId") or "",
            len(c.get("pagosDuplicados") or ()), len(c.get("pagosMontoDistinto") or ()),
            len(c.get("pagosPedidoCancelado") or ()), len(c.get("codiQrIds") or ()), len(c.get("pushIds") or ()),
            datetime.fromtimestamp(int(c.get("creado", 0)), tz=timezone.utc).isoformat(timespec="seconds"),
            c.get("origen") or "", ("sí" if c.get("verificadoEnPey") else "no") if c.get("status") == "PAGADO" else "",
            str(metricas.comision_tarjeta(c.get("amount", 0))) if c.get("status") == "PAGADO" else "",
        ])
    return "\ufeff" + salida.getvalue()
