"""Conciliación pura: solo por ids y metadata.externalMetadata, nunca por concepto."""

import json
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

EVENTOS_DE_PAGO = {"codi.qr.payment_received", "codi.pn.payment_received"}
ESTADOS_COBRABLES = {"PENDIENTE", "VENCIDO", "MONTO_DISTINTO"}


class Resultado(StrEnum):
    PAGADO = "PAGADO"
    DUPLICADO = "DUPLICADO"
    YA_PROCESADO = "YA_PROCESADO"
    MONTO_DISTINTO = "MONTO_DISTINTO"
    DESCONOCIDO = "DESCONOCIDO"
    IGNORADO = "IGNORADO"
    PEDIDO_CANCELADO = "PEDIDO_CANCELADO"
    NO_CONFIRMADO_EN_PEY = "NO_CONFIRMADO_EN_PEY"


@dataclass(frozen=True)
class Pago:
    tipo: str | None
    monto: Decimal
    charge_id: str | None
    shop: str | None
    order_id: str | None
    codi_qr_id: str | None
    transaction_id: str | None
    tracking_key: str | None
    num_ref: str | None
    date_paid: str | None


def centavos(valor) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"))


def _external_metadata(meta: dict) -> dict:
    ext = meta.get("externalMetadata") or {}
    if isinstance(ext, str):
        try:
            ext = json.loads(ext)
        except ValueError:
            return {}
    return ext if isinstance(ext, dict) else {}


def extraer_pago(payload: dict) -> Pago:
    datos = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    meta = datos.get("metadata") or {}
    ext = _external_metadata(meta)
    return Pago(
        tipo=payload.get("type") or payload.get("event"),
        monto=centavos(datos.get("amount", 0)),
        charge_id=ext.get("chargeId"),
        shop=ext.get("shop"),
        order_id=ext.get("orderId"),
        codi_qr_id=datos.get("codiQrId"),
        transaction_id=datos.get("transactionId"),
        tracking_key=meta.get("trackingKey"),
        num_ref=datos.get("numRef"),
        date_paid=datos.get("datePaid"),
    )


def conciliar(cargo: dict | None, pago: Pago) -> Resultado:
    if cargo is None:
        return Resultado.DESCONOCIDO
    if pago.codi_qr_id and pago.codi_qr_id not in cargo.get("codiQrIds", set()):
        return Resultado.DESCONOCIDO
    if pago.transaction_id and (
        pago.transaction_id == cargo.get("transactionId")
        or pago.transaction_id in cargo.get("pagosDuplicados", set())
        or pago.transaction_id in cargo.get("pagosMontoDistinto", set())
        or pago.transaction_id in cargo.get("pagosPedidoCancelado", set())
    ):
        return Resultado.YA_PROCESADO
    if cargo["status"] == "CANCELADO":
        return Resultado.PEDIDO_CANCELADO
    if cargo["status"] == "PAGADO":
        return Resultado.DUPLICADO
    if centavos(cargo["amount"]) != pago.monto:
        return Resultado.MONTO_DISTINTO
    if cargo["status"] in ESTADOS_COBRABLES:
        return Resultado.PAGADO
    return Resultado.DESCONOCIDO


def estado_por_barrido(cargo: dict, ahora: int) -> str | None:
    if cargo["status"] == "PENDIENTE" and ahora >= int(cargo["expiresAt"]):
        return "VENCIDO"
    return None
