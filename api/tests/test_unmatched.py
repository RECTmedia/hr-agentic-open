"""People with no application: one reply a day at most (or none, by setting), an inbox for HR, deleted after 30 days."""
from app import candidate_chat, db
from tests.test_whatsapp import _inbound, wa  # noqa: F401  (the fixture)

STRANGER = "6289900001111@c.us"


async def test_a_stranger_gets_one_reply_a_day_and_lands_in_the_inbox(client, as_user, hr_user, wa):  # noqa: F811
    for i in range(3):
        await _inbound(client, f"halo kak {i}", f"s{i}", STRANGER)
    assert len(wa) == 1 and "/karir" in wa[0][1]  # once, with where to apply
    as_user(hr_user)
    (one,) = (await client.get("/inbox/unmatched")).json()["senders"]  # one sender, its messages newest first
    assert [m["body"] for m in one["messages"]] == ["halo kak 2", "halo kak 1", "halo kak 0"] and one["channel"] == "whatsapp"
    assert one["count"] == 3
    r = await client.post(f"/inbox/unmatched/whatsapp/{one['messages'][0]['id']}/handled")
    assert r.status_code == 200 and (await client.get("/inbox/unmatched")).json()["senders"][0]["count"] == 2


async def test_replies_can_be_turned_off(client, as_user, hr_user, wa):  # noqa: F811
    as_user(hr_user)
    assert (await client.get("/settings/inbox")).json() == {"reply": True}
    await client.put("/settings/inbox", json={"reply": False})
    await _inbound(client, "halo", "s9", STRANGER)
    assert wa == [] and (await client.get("/inbox/unmatched")).json()["total"] == 1


async def test_after_30_days_a_strangers_messages_are_deleted(client, wa):  # noqa: F811
    await _inbound(client, "halo", "s1", STRANGER)
    async with db.pool.connection() as conn:
        await conn.execute("update whatsapp_messages set at = now() - interval '31 days'")
    assert await db.purge_unmatched() == 2  # their message and our reply
    assert await db.unmatched_messages() == []


async def test_a_candidates_messages_are_never_in_the_inbox_nor_deleted(client, app_id, hr_user, wa, screen_sequence):  # noqa: F811
    from tests.test_whatsapp import _asked
    await _asked(app_id, hr_user, screen_sequence)
    async with db.pool.connection() as conn:
        await conn.execute("update whatsapp_messages set at = now() - interval '40 days'")
    assert await db.unmatched_messages() == [] and await db.purge_unmatched() == 0


def test_the_reply_no_longer_promises_a_call_back():
    assert "menghubungi Anda" not in candidate_chat.NO_APPLICATION


async def _stranger_mail(address: str, body: str, minutes_ago: int = 0) -> None:
    async with db.pool.connection() as conn:
        await conn.execute("insert into email_messages (direction, address, body, at) values ('in', %s, %s, now() - make_interval(mins => %s))",
                           (address, body, minutes_ago))


async def test_the_inbox_lists_senders_newest_first_ten_a_page(client, as_user, hr_user):
    for n in range(12):  # sender 0 wrote last
        await _stranger_mail(f"orang{n}@example.com", f"pesan {n}", minutes_ago=n)
    as_user(hr_user)
    first = (await client.get("/inbox/unmatched", params={"page": 1, "per_page": 10})).json()
    assert first["total"] == 12 and len(first["senders"]) == 10 and first["senders"][0]["sender"] == "orang0@example.com"
    second = (await client.get("/inbox/unmatched", params={"page": 2, "per_page": 10})).json()
    assert [s["sender"] for s in second["senders"]] == ["orang10@example.com", "orang11@example.com"]
    assert (await client.get("/inbox/unmatched", params={"per_page": 101})).status_code == 422


async def test_one_email_sender_in_any_case_is_one_row_and_handled_at_once(client, as_user, hr_user):
    await _stranger_mail("Tanya@Example.com", "satu", 5)
    await _stranger_mail("tanya@example.com", "dua", 1)
    await _stranger_mail("lain@example.com", "tiga", 3)
    as_user(hr_user)
    senders = (await client.get("/inbox/unmatched")).json()["senders"]
    assert [(s["sender"], s["count"]) for s in senders] == [("tanya@example.com", 2), ("lain@example.com", 1)]
    r = await client.post("/inbox/unmatched/email/sender/handled", json={"sender": "TANYA@example.com"})
    assert r.status_code == 200 and r.json()["handled"] == 2
    assert [s["sender"] for s in (await client.get("/inbox/unmatched")).json()["senders"]] == ["lain@example.com"]
    assert (await client.post("/inbox/unmatched/email/sender/handled", json={"sender": "nobody@example.com"})).status_code == 404
