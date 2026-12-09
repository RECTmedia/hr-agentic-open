from app import activity, db
from app.pipeline import runner


async def test_trail_follows_the_demo_flow_with_role_labels(client, app_id, hr_user, as_user, sent_confirmations):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    token = sent_confirmations[-1][1].rsplit("/", 1)[1]
    await client.post(f"/confirm/{token}", json={"interest": True, "salary_min": 5_000_000, "salary_max": 5_500_000,
                                                 "domicile": "Bekasi", "start_date_text": "Senin"})
    as_user(hr_user)
    steps = (await client.get(f"/applications/{app_id}/trail")).json()["steps"]
    pairs = [(s["role"], s["text"]) for s in steps]
    assert pairs[0] == ("Penilai CV", "dinilai, Rekomendasi kuat")
    assert pairs.index(("HR", "mengirim form konfirmasi")) < pairs.index(("Agent Kandidat", "dihubungi via email"))
    assert ("Agent Kandidat", "menjawab gaji 5–5,5 jt") in pairs
    assert pairs[-1] == (None, "menunggu persetujuan Anda") and steps[-1]["at"] is None
    # only the two agents are called agent; Penilai CV and Penjadwal stay tools
    assert {s["role"] for s in steps if "agent" in (s["role"] or "").lower()} <= {"Agent HR", "Agent Kandidat"}
    assert ("Cocok 100%", "belum") in pairs or ("Cocok 100%", "ya") in pairs


async def test_trail_unknown_is_404(client, hr_user, as_user):
    as_user(hr_user)
    r = await client.get("/applications/00000000-0000-0000-0000-000000000000/trail")
    assert r.status_code == 404


async def test_today_counts_per_role(client, app_id, hr_user, as_user):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    as_user(hr_user)
    r = (await client.get("/activity/today")).json()
    roles = {x["role"]: x["lines"] for x in r["roles"]}
    assert list(roles) == ["Penilai CV", "Agent Kandidat", "Penjadwal", "Agent HR"]
    assert roles["Penilai CV"][0] == "1 CV dinilai" and roles["Agent Kandidat"][0] == "1 kandidat dihubungi"
    assert roles["Agent HR"][0] == "cek pagi belum berjalan"


async def test_failed_screening_is_not_counted_as_dinilai(client, app_id, hr_user, as_user):
    await runner.run_screening(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update applications set ai_error = 'unreadable' where id = %s", (app_id,))
        await conn.execute("update ai_runs set ok = false where application_id = %s", (app_id,))
    as_user(hr_user)
    steps = (await client.get(f"/applications/{app_id}/trail")).json()["steps"]
    assert steps[0]["text"] == "CV gagal dinilai, Perlu dicek"
    roles = {x["role"]: x["lines"] for x in (await client.get("/activity/today")).json()["roles"]}
    assert roles["Penilai CV"][0] == "0 CV dinilai"
