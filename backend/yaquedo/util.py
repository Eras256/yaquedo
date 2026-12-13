import re
import unicodedata


def num_ref(numero_pedido: int) -> str:
    """pey rechaza en el banco un cobro sin numRef; siempre de 1 a 7 dígitos."""
    n = int(numero_pedido) % 10_000_000
    return str(n or 1)


def concepto(texto: str) -> str:
    """pey sanea el concepto; lo mandamos ya limpio (ASCII, letras, números y espacios, máx. 40)."""
    ascii_ = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    limpio = re.sub(r"[^A-Za-z0-9 ]", "", ascii_)
    return re.sub(r" +", " ", limpio).strip()[:40]
