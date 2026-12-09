"""Excel and PDF for the two reports. Every value is escaped (HTML) or defused (Excel) here, once."""
import io
import os
import re
import sys
from datetime import datetime
from html import escape as esc
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font

from app.reports import cost

WIB = ZoneInfo("Asia/Jakarta")
DATETIME = "%-d %b %Y, %H:%M"
TITLES = {"attention": "Perlu perhatian", "finalists": "Perbandingan finalis"}
NO_PICK = "Tidak ada saran AI kali ini."
# Stage labels are the web's (web/lib/stages.ts); the STUCK titles below are this report's own.
STAGES = {
    "screening": "Sedang dinilai", "needs_review": "Perlu ditinjau", "confirming": "Menunggu konfirmasi",
    "shortlisted": "Siap wawancara", "withdrawn": "Mundur",
    "interview_invited": "Undangan dikirim", "interview_booked": "Wawancara terjadwal", "offer": "Penawaran",
    "rejected_pending": "Ditolak, belum diberi kabar", "rejected": "Ditolak",
}
STUCK = {
    "review": "Menunggu tinjauan HR", "not_booked": "Belum memesan jadwal wawancara", "decision": "Menunggu keputusan",
    "to_notify": "Kabar penolakan belum dikirim",
}


MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")


def _wib(iso: str, fmt: str) -> str:
    """DATETIME gives "5 Des 2026, 14.30" with Indonesian month names (strftime's are English); other formats as given."""
    t = datetime.fromisoformat(iso).astimezone(WIB)
    return f"{t.day} {MONTHS[t.month - 1]} {t.year}, {t:%H}.{t:%M}" if fmt == DATETIME else t.strftime(fmt)


def _tables(kind: str, report: dict) -> list[tuple[str, list[str], list[list]]]:
    """(sheet name, header, rows) for each table, shared by Excel and HTML."""
    if kind == "attention":
        jobs = report["jobs"]
        stuck = [[j["title"], STUCK[k], i["name"], i["days"]] for j in jobs for k, items in j["stuck"].items() for i in items]
        return [
            ("Ringkasan", ["Lowongan", *STAGES.values()], [[j["title"], *(j["counts"].get(s, 0) for s in STAGES)] for j in jobs]),
            ("Tertahan", ["Lowongan", "Daftar", "Nama", "Hari"], stuck),
            ("Biaya AI", ["Lowongan", "Biaya AI (Rp)", "Siap wawancara", "Per kandidat siap wawancara (Rp)"], [
                [j["title"], (idr := cost.cost_idr(j.get("ai_cost") or {"usd": 0.0, "ready": 0}))["total"],
                 (j.get("ai_cost") or {}).get("ready", 0), idr["per_ready"]]
                for j in jobs
            ]),
        ]
    rows = [
        [
            f["name"], STAGES.get(f["stage"], f["stage"]), f["skills_score"], f["experience_score"],
            f'{f["must_met"]} dari {f["must_total"]}', f'{f["nice_met"]} dari {f["nice_total"]}', "; ".join(f["gaps"]),
            _wib(f["interview"]["start_at"], DATETIME) if f["interview"] else "",
            (f["interview"] or {}).get("notes") or "",
        ]
        for f in report["finalists"]
    ]
    head = ["Nama", "Tahap", "Keahlian", "Pengalaman", "Syarat wajib", "Nilai tambah", "Kekurangan", "Wawancara (WIB)", "Catatan"]
    return [("Finalis", head, rows)]


def _safe(v):
    return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v


def _pick_rows(pick: dict | None) -> list[list]:
    if not pick:
        return [[NO_PICK]]
    return [
        ["Kandidat yang disarankan", pick["name"]], [],
        ["Alasan", "Bukti"], *([r["text"], r["evidence"]] for r in pick["reasons"]),
        *([[], ["Risiko"], *([r] for r in pick["risks"])] if pick["risks"] else []),
    ]


def to_xlsx(kind: str, report: dict, pick: dict | None = None) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    sheets = _tables(kind, report)
    if kind == "finalists":
        sheets.insert(0, ("Saran AI", [], _pick_rows(pick)))  # the pick opens the report
        if report.get("ai_cost"):
            sheets.append(("Biaya AI", [], [[f"Biaya AI lowongan ini: {cost.cost_line(report['ai_cost'])}"]]))
    for name, head, rows in sheets:
        ws = wb.create_sheet(name)
        ws.append([f"Dibuat {_wib(report['generated_at'], DATETIME)} (WIB)"])
        ws.append([])
        if head:
            ws.append([_safe(h) for h in head])
            for c in ws[ws.max_row]:
                c.font = Font(bold=True)
        for r in rows:
            ws.append([_safe(v) for v in r])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(max((len(str(c.value or "")) for c in col), default=8) + 2, 50)
            for c in col:
                c.alignment = Alignment(wrap_text=True, vertical="top")
                if c.data_type == "f":  # openpyxl reads a string starting with "=" as a formula; in xlsx only "=" does
                    c.data_type = "s"  # an inline string: shown as typed, never run
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


_CSS = """
@page { size: A4 %s; margin: 16mm; }
body { font-family: "Helvetica Neue", Arial, sans-serif; color: #1F1D1A; font-size: 10pt; line-height: 1.4; }
h1, h2, h3 { color: #1F6B5C; margin: 0 0 6pt; }
h1 { font-size: 20pt; } h2 { font-size: 13pt; margin-top: 18pt; } h3 { font-size: 11pt; margin-top: 10pt; }
.meta { margin: 0 0 12pt; }
table { border-collapse: collapse; width: 100%%; font-size: 9pt; }
th { color: #1F6B5C; text-align: left; border-bottom: 1.5pt solid #1F6B5C; padding: 4pt 6pt; }
td { border-bottom: 0.5pt solid #D9D4CC; padding: 4pt 6pt; vertical-align: top; }
tr { break-inside: avoid; }
blockquote { background: #FBEBCF; margin: 3pt 0 8pt; padding: 5pt 8pt; }
"""


def _table_html(head: list[str], rows: list[list]) -> str:
    cell = lambda tag, v: f"<{tag}>{esc('' if v is None else str(v))}</{tag}>"  # noqa: E731
    body = "".join("<tr>" + "".join(cell("td", v) for v in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{''.join(cell('th', h) for h in head)}</tr></thead><tbody>{body}</tbody></table>"


def _pick_html(pick: dict | None) -> str:
    if not pick:
        return f"<h2>Saran AI</h2><p>{NO_PICK}</p>"
    reasons = "".join(f"<li>{esc(r['text'])}<blockquote>{esc(r['evidence'])}</blockquote></li>" for r in pick["reasons"])
    risks = "<h3>Risiko</h3><ul>" + "".join(f"<li>{esc(r)}</li>" for r in pick["risks"]) + "</ul>" if pick["risks"] else ""
    return f"<h2>Saran AI</h2><p>Disarankan: <strong>{esc(pick['name'])}</strong></p><ul>{reasons}</ul>{risks}"


def html(kind: str, report: dict, pick: dict | None = None) -> str:
    spent = f"Biaya AI lowongan ini: {cost.cost_line(report['ai_cost'])}<br>" if report.get("ai_cost") else ""
    sub = f"<p class=meta>{esc(report['title'])}<br>{spent}" if kind == "finalists" else "<p class=meta>"
    sections = "".join(
        f"<h2>{esc(name)}</h2>" + (_table_html(head, rows) if rows else "<p>Tidak ada data.</p>")
        for name, head, rows in _tables(kind, report)
    )
    ai = _pick_html(pick) if kind == "finalists" else ""  # the pick opens the finalist comparison
    return (
        f'<!doctype html><html lang="id"><head><meta charset="utf-8"><title>{esc(TITLES[kind])}</title>'
        f"<style>{_CSS % ('landscape' if kind == 'finalists' else 'portrait')}</style></head><body>"
        f"<h1>{TITLES[kind]}</h1>{sub}Dibuat {_wib(report['generated_at'], DATETIME)} (WIB)</p>"
        f"{ai}{sections}</body></html>"
    )


def to_pdf(kind: str, report: dict, pick: dict | None = None) -> bytes:
    return html_to_pdf(html(kind, report, pick))


def html_to_pdf(page: str) -> bytes:
    # shortcut: dev-only library path for Homebrew's pango; could move to the launch config. Production installs libpango-1.0-0 libpangoft2-1.0-0 from apt.
    if sys.platform == "darwin" and os.path.isdir("/opt/homebrew/lib") and "DYLD_FALLBACK_LIBRARY_PATH" not in os.environ:
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = "/opt/homebrew/lib"
    import weasyprint

    return weasyprint.HTML(string=page).write_pdf()


def filename(kind: str, report: dict, fmt: str) -> str:
    what = _wib(report["generated_at"], "%Y-%m-%d") if kind == "attention" else re.sub(r'[/\\:*?"<>|]', "-", report["title"])
    return f"{TITLES[kind]}, {what}.{fmt}"
