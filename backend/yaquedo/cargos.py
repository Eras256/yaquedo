import time
import uuid

from . import datos, pey, secretos
from .conciliacion import centavos
from .util import concepto, num_ref

VIGENCIA_QR = 15 * 60


def metadata(cargo: dict) -> dict:
    return {"shop": cargo["shop"], "orderId": cargo.get("orderId", ""), "chargeId": cargo["chargeId"]}


def crear(shop: str, order_id: str, numero_pedido: int, monto, ahora: int | None = None,
          confirmacion: str | None = None) -> dict:
    """Crea el cargo y su QR. Si el pedido ya tiene cargo, lo devuelve (reintentos de Shopify)."""
    existente = datos.cargo_por_pedido(shop, order_id)
    if existente:
        return existente
    api_key = secretos.pey_api_key(shop)
    if not api_key:
        raise RuntimeError(f"la tienda {shop} no tiene API key de pey en SSM")
    ahora = ahora or int(time.time())
    cargo = {
        "chargeId": uuid.uuid4().hex,
        "shop": shop,
        "orderId": str(order_id),
        "shopOrder": f"{shop}#{order_id}",
        "numeroPedido": int(numero_pedido),
        "numRef": num_ref(numero_pedido),
        "concept": concepto(f"Pedido {numero_pedido}"),
        "amount": centavos(monto),
        "status": "PENDIENTE",
        "metafieldSync": "PENDIENTE",
        "creado": ahora,
    }
    if confirmacion:
        cargo["confirmationNumber"] = confirmacion.strip().upper()
    qr = pey.crear_qr(api_key, cargo["amount"], cargo["concept"], cargo["numRef"], VIGENCIA_QR, metadata(cargo))
    cargo |= {
        "codiQrId": qr["id"],
        "codiQrIds": {qr["id"]},
        "qrString": qr["qrString"],
        "expiresAt": ahora + VIGENCIA_QR,
    }
    datos.crear_cargo(cargo)
    return cargo


def renovar(cargo: dict, ahora: int | None = None) -> dict:
    api_key = secretos.pey_api_key(cargo["shop"])
    ahora = ahora or int(time.time())
    qr = pey.crear_qr(api_key, cargo["amount"], cargo["concept"], cargo["numRef"], VIGENCIA_QR, metadata(cargo))
    datos.renovar_qr(cargo["chargeId"], qr["id"], qr["qrString"], ahora + VIGENCIA_QR)
    return datos.obtener_cargo(cargo["chargeId"])


def push(cargo: dict, telefono: str) -> str:
    api_key = secretos.pey_api_key(cargo["shop"])
    r = pey.crear_push(
        api_key, telefono, cargo["amount"], cargo["concept"], cargo["numRef"], 360, metadata(cargo)
    )
    datos.registrar_push(cargo["chargeId"], r["transactionId"])
    return r["transactionId"]
