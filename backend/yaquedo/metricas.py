"""Números públicos de Ya Quedó y la comisión de tarjeta que una tienda no pagó.

Todo sale de la tabla de cobros: nada de datos del cliente, de la tienda ni del pedido."""

import statistics
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

# Shopify Payments, plan Basic, tarjeta estándar en línea, México.
# Fuente: https://www.shopify.com/mx/precios, leída el 14-dic-2026. La página no dice si incluye IVA.
TARIFA_PORCENTAJE = Decimal("0.035")
TARIFA_FIJA = Decimal("3.00")
TARIFA_TEXTO = "3.5% + $3.00 MXN por pedido (Shopify Payments, plan Basic, tarjeta en línea)"
TARIFA_FUENTE = "https://www.shopify.com/mx/precios"
TARIFA_FECHA = "2026-12-14"


def comision_tarjeta(monto) -> Decimal:
    m = Decimal(str(monto))
    return (m * TARIFA_PORCENTAJE + TARIFA_FIJA).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def segundos(fecha) -> float | None:
    """datePaid de pey: ISO 8601 o epoch (segundos o milisegundos)."""
    if fecha in (None, ""):
        return None
    texto = str(fecha).strip()
    try:
        n = float(texto)
        return n / 1000 if n > 1e12 else n
    except ValueError:
        pass
    try:
        d = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def _mediana(valores: list[float]) -> int | None:
    validos = [v for v in valores if 0 <= v <= 24 * 3600]
    return round(statistics.median(validos)) if validos else None


def pagados(cargos: list[dict]) -> list[dict]:
    return [c for c in cargos if c.get("status") == "PAGADO" and c.get("transactionId")]


def resumen(cargos: list[dict], tiendas: list[dict]) -> dict:
    p = pagados(cargos)
    del_qr = [segundos(c.get("datePaid")) - int(c["creado"]) for c in p
              if segundos(c.get("datePaid")) is not None and c.get("creado")]
    del_banco = [int(c["registradoEn"]) - segundos(c.get("datePaid")) for c in p
                 if c.get("registradoEn") and segundos(c.get("datePaid")) is not None]
    fechas = [segundos(c.get("datePaid")) for c in p if segundos(c.get("datePaid")) is not None]
    return {
        "pedidosPagadosConCodi": len(p),
        "montoCobradoMxn": str(sum((Decimal(str(c.get("amount", 0))) for c in p), Decimal("0.00"))),
        "comisionDeTarjetaNoPagadaMxn": str(sum((comision_tarjeta(c.get("amount", 0)) for c in p), Decimal("0.00"))),
        "medianaSegundosDelQrAlPago": _mediana(del_qr),
        "medianaSegundosDelBancoAlPedidoPagado": _mediana(del_banco),
        "conAvisoDelBancoMedido": len(del_banco),
        "confirmadosEnPeyConConsultaPropia": sum(1 for c in p if c.get("verificadoEnPey")),
        "rescatadosSinAviso": sum(1 for c in p if c.get("origen") in ("consulta", "barrido")),
        "conOrigenRegistrado": sum(1 for c in p if c.get("origen")),
        "pagosDoblesDetectados": sum(len(c.get("pagosDuplicados") or ()) for c in cargos),
        "qrRenovados": sum(max(len(c.get("codiQrIds") or ()) - 1, 0) for c in cargos),
        "tiendasConectadas": sum(1 for t in tiendas if t.get("estado") != "DESINSTALADA"),
        "ultimoPago": datetime.fromtimestamp(max(fechas), tz=timezone.utc).isoformat(timespec="seconds") if fechas else None,
        "tarifaDeReferencia": {"texto": TARIFA_TEXTO, "fuente": TARIFA_FUENTE, "leida": TARIFA_FECHA},
    }


def ahorro_de_tienda(cargos: list[dict], ahora: int) -> dict:
    """Pedidos pagados con CoDi en el mes en curso (hora de México, UTC-6) y su comisión de tarjeta."""
    mes = datetime.fromtimestamp(ahora - 6 * 3600, tz=timezone.utc).strftime("%Y-%m")
    del_mes = [c for c in pagados(cargos)
               if datetime.fromtimestamp(int(c.get("registradoEn") or c.get("creado") or 0) - 6 * 3600,
                                         tz=timezone.utc).strftime("%Y-%m") == mes]
    return {
        "mes": mes,
        "pedidos": len(del_mes),
        "cobradoMxn": str(sum((Decimal(str(c.get("amount", 0))) for c in del_mes), Decimal("0.00"))),
        "comisionNoPagadaMxn": str(sum((comision_tarjeta(c.get("amount", 0)) for c in del_mes), Decimal("0.00"))),
        "tarifa": TARIFA_TEXTO, "fuente": TARIFA_FUENTE, "leida": TARIFA_FECHA,
    }
