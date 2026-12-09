"""AI cost in rupiah. Only settings here, so the renderer, the data module and the email can all use it."""
from app.config import settings


def cost_idr(cost: dict) -> dict:
    """{"total": Rp total, "per_ready": Rp per Siap wawancara candidate or None} as whole rupiah."""
    total = round(cost["usd"] * settings.usd_idr)
    return {"total": total, "per_ready": round(total / cost["ready"]) if cost["ready"] else None}


def rupiah(n: int) -> str:
    return "Rp " + f"{n:,}".replace(",", ".")


def cost_line(cost: dict) -> str:
    idr = cost_idr(cost)
    per = f" ({rupiah(idr['per_ready'])} per kandidat siap wawancara)" if idr["per_ready"] is not None else ""
    return f"{rupiah(idr['total'])}{per}"
