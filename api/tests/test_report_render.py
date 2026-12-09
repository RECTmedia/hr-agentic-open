from io import BytesIO

import openpyxl

from app.reports import render

ANI = "a0000000-0000-4000-8000-000000000009"
PICK = {
    "application_id": ANI, "name": "Ani Lestari",
    "reasons": [{"text": "Ani led the monthly close.", "evidence": "memimpin tutup buku bulanan"}],
    "risks": ["No audit experience yet."],
}


def _finalists(name="Ani Lestari", title="Finance Manager"):
    return {
        "job_id": "j1", "title": title, "generated_at": "2026-12-03T01:02:03+00:00",
        "finalists": [
            {
                "application_id": ANI, "name": name, "stage": "interview_booked", "skills_score": 82, "experience_score": 70,
                "must_met": 2, "must_total": 3, "nice_met": 1, "nice_total": 3, "gaps": ["No audit", "No SAP"],
                "interview": {"start_at": "2026-12-05T07:30:00+00:00", "status": "booked", "notes": "Calm."},
                "brief_summary": "x", "evidence": [],
            },
            {
                "application_id": "b", "name": "Budi", "stage": "shortlisted", "skills_score": None, "experience_score": None,
                "must_met": 0, "must_total": 0, "nice_met": 0, "nice_total": 0, "gaps": [], "interview": None,
                "brief_summary": None, "evidence": [],
            },
        ],
    }


def _attention(name="Siti"):
    return {
        "generated_at": "2026-12-03T18:30:00+00:00",  # already 4 Dec in WIB
        "jobs": [{
            "job_id": "j1", "title": "Finance Manager", "counts": {"needs_review": 2, "shortlisted": 1},
            "stuck": {"review": [{"application_id": "a", "name": name, "days": 3}], "not_booked": [], "decision": [], "to_notify": []},
            "ai_cost": {"usd": 0.5, "ready": 1},
        }],
    }


def _wb(data: bytes):
    return openpyxl.load_workbook(BytesIO(data))


def _rows(ws):
    return [[c for c in r] for r in ws.iter_rows(min_row=3, values_only=True)]  # below the "Generated" line and a blank row


def test_xlsx_finalists_sheets_and_values():
    wb = _wb(render.to_xlsx("finalists", _finalists(), PICK))
    assert wb.sheetnames == ["Saran AI", "Finalis"]  # the pick opens the report
    head, ani, budi = _rows(wb["Finalis"])
    assert head[:2] == ["Nama", "Tahap"]
    assert ani == ["Ani Lestari", "Wawancara terjadwal", 82, 70, "2 dari 3", "1 dari 3", "No audit; No SAP", "5 Des 2026, 14.30", "Calm."]
    assert budi[1] == "Siap wawancara" and budi[2] is None
    ai = [c for r in _rows(wb["Saran AI"]) for c in r]
    assert "Ani Lestari" in ai and "memimpin tutup buku bulanan" in ai and "No audit experience yet." in ai


def test_xlsx_attention_sheets():
    wb = _wb(render.to_xlsx("attention", _attention()))
    assert wb.sheetnames == ["Ringkasan", "Tertahan", "Biaya AI"]
    head, row = _rows(wb["Ringkasan"])
    assert head[:5] == ["Lowongan", "Sedang dinilai", "Perlu ditinjau", "Menunggu konfirmasi", "Siap wawancara"]
    assert row[:5] == ["Finance Manager", 0, 2, 0, 1]
    assert _rows(wb["Tertahan"])[1] == ["Finance Manager", "Menunggu tinjauan HR", "Siti", 3]


def test_excel_never_writes_formulas():
    formula = '=HYPERLINK("http://x","go")'
    wb = _wb(render.to_xlsx("finalists", _finalists(name=formula), {**PICK, "risks": ["- bullet", "@SUM(1)"]}))
    cell = wb["Finalis"]["A4"]
    assert cell.value == formula and cell.data_type == "s"  # text, with no visible apostrophe
    ai = [c.value for r in wb["Saran AI"].iter_rows() for c in r]
    assert "- bullet" in ai and "@SUM(1)" in ai  # only "=" makes a formula in xlsx: the rest is written as-is
    assert not [c for ws in wb for r in ws.iter_rows() for c in r if c.data_type == "f"]
    assert wb["Finalis"]["C4"].value == 82  # numbers stay numbers
    stuck = _wb(render.to_xlsx("attention", _attention(name="+cmd|' /C calc'!A0")))["Tertahan"]["C4"]
    assert stuck.value == "+cmd|' /C calc'!A0" and stuck.data_type == "s"


def test_every_sheet_opens_with_the_generated_line():
    fin = _wb(render.to_xlsx("finalists", _finalists(), PICK))
    assert [ws["A1"].value for ws in fin] == ["Dibuat 3 Des 2026, 08.02 (WIB)"] * 2
    att = _wb(render.to_xlsx("attention", _attention()))
    assert [ws["A1"].value for ws in att] == ["Dibuat 4 Des 2026, 01.30 (WIB)"] * 3


def test_xlsx_survives_control_characters():
    assert _wb(render.to_xlsx("attention", _attention(name="Si\x00ti\x07")))["Tertahan"]["C4"].value == "Siti"


def test_html_is_escaped():
    out = render.html("finalists", _finalists(name="<script>alert(1)</script>", title="<b>Ops</b>"), {
        **PICK, "name": "<i>x</i>", "reasons": [{"text": "<img src=x>", "evidence": "<u>q</u>"}], "risks": ["<svg>"],
    })
    assert "&lt;script&gt;" in out
    for raw in ("<script>", "<b>Ops", "<i>x", "<img", "<u>q", "<svg>"):
        assert raw not in out
    assert "<script>" not in render.html("attention", _attention(name="<script>"))


def test_html_content_and_palette():
    out = render.html("finalists", _finalists(), PICK)
    for text in ("Perbandingan finalis", "Finance Manager", "Dibuat 3 Des 2026, 08.02 (WIB)", "Saran AI",
                 "Wawancara terjadwal", "2 dari 3", "5 Des 2026, 14.30", "#FBEBCF", "#1F1D1A", "#1F6B5C", '"Helvetica Neue", Arial, sans-serif'):
        assert text in out
    assert "gradient" not in out
    att = render.html("attention", _attention())
    assert "Perlu perhatian" in att and "Dibuat 4 Des 2026, 01.30 (WIB)" in att and "Menunggu tinjauan HR" in att


def test_the_pick_opens_the_finalist_comparison():
    out = render.html("finalists", _finalists(), PICK)
    assert out.index("<h2>Saran AI</h2>") < out.index("<h3>Risiko</h3>") < out.index("<h2>Finalis</h2>") < out.index("<table")
    none = render.html("finalists", _finalists(), None)
    assert none.index("Tidak ada saran AI kali ini.") < none.index("<table")


def test_pdf_is_a_pdf():
    assert render.to_pdf("finalists", _finalists(), PICK)[:5] == b"%PDF-"
    assert render.to_pdf("attention", _attention())[:5] == b"%PDF-"


def test_no_pick_shows_the_fallback_line():
    assert "Tidak ada saran AI kali ini." in render.html("finalists", _finalists(), None)
    ws = _wb(render.to_xlsx("finalists", _finalists(), None))["Saran AI"]
    assert ["Tidak ada saran AI kali ini."] in [[c for c in r if c] for r in ws.iter_rows(values_only=True)]


def test_filename_rules():
    assert render.filename("finalists", _finalists(title="Finance/Ops"), "pdf") == "Perbandingan finalis, Finance-Ops.pdf"
    assert render.filename("finalists", _finalists(title='a\\b:c*d?e"f<g>h|i'), "xlsx") == "Perbandingan finalis, a-b-c-d-e-f-g-h-i.xlsx"
    assert render.filename("attention", _attention(), "xlsx") == "Perlu perhatian, 2026-12-04.xlsx"


def test_stage_labels_match_the_web():
    assert render.STAGES == {
        "screening": "Sedang dinilai", "needs_review": "Perlu ditinjau", "confirming": "Menunggu konfirmasi",
        "shortlisted": "Siap wawancara", "withdrawn": "Mundur",
        "interview_invited": "Undangan dikirim", "interview_booked": "Wawancara terjadwal", "offer": "Penawaran",
        "rejected_pending": "Ditolak, belum diberi kabar", "rejected": "Ditolak",
    }


def test_attention_has_an_ai_cost_sheet_in_rupiah(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "usd_idr", 16_000.0)
    rows = _rows(_wb(render.to_xlsx("attention", _attention()))["Biaya AI"])
    assert rows[1] == ["Finance Manager", 8000, 1, 8000]
