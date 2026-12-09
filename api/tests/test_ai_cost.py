from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app import db
from app.ai import usage
from app.ai.schemas import Checklist, ChecklistItem
from app.config import settings
from app.pipeline import runner
from app.reports import cost, data
from tests.conftest import _screen


def _msg(inp: int, out: int) -> AIMessage:
    # the callback counts a message only when it names its model, as ChatOpenAI's do
    return AIMessage(content="ok", usage_metadata={"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out},
                     response_metadata={"model_name": "test-model"})


async def test_tracked_sums_every_call_in_the_block():
    model = FakeMessagesListChatModel(responses=[_msg(1000, 200), _msg(500, 100)])
    with usage.tracked() as cb:
        await model.ainvoke("a")
        await model.ainvoke("b")  # a retry is paid for too
    assert usage.totals(cb) == (1500, 300)


def test_cost_uses_the_price_settings(monkeypatch):
    monkeypatch.setattr(settings, "llm_input_usd_per_m", 2.0)
    monkeypatch.setattr(settings, "llm_output_usd_per_m", 10.0)
    assert usage.cost_usd((1_000_000, 100_000)) == 3.0
    assert usage.cost_usd(None) is None


def test_rupiah_lines(monkeypatch):
    monkeypatch.setattr(settings, "usd_idr", 16_000.0)
    assert cost.cost_idr({"usd": 0.5, "ready": 4}) == {"total": 8000, "per_ready": 2000}
    assert cost.cost_line({"usd": 0.5, "ready": 4}) == "Rp 8.000 (Rp 2.000 per kandidat siap wawancara)"
    assert cost.cost_line({"usd": 0.5, "ready": 0}) == "Rp 8.000"


async def test_screening_and_brief_rows_carry_tokens_and_the_job_adds_them_up(app_id, monkeypatch, client, hr_user, as_user):
    async def fake_screen(data, mime, checklist):
        await FakeMessagesListChatModel(responses=[_msg(4000, 800)]).ainvoke("cv")
        return _screen()
    from app.ai import screening
    monkeypatch.setattr(screening, "screen_cv", fake_screen)
    await runner.run_screening(app_id)
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "select input_tokens, output_tokens, cost_usd, job_id from ai_runs where application_id = %s and step = 'screen_cv'", (app_id,)
        )).fetchone()
        await conn.execute("update applications set ready_at = now() where id = %s", (app_id,))
    expected = 4000 * settings.llm_input_usd_per_m / 1e6 + 800 * settings.llm_output_usd_per_m / 1e6
    assert (row["input_tokens"], row["output_tokens"]) == (4000, 800) and float(row["cost_usd"]) == round(expected, 6)
    job_id = str(row["job_id"])
    costs = await data.ai_costs([job_id])
    assert costs[job_id]["ready"] == 1 and abs(costs[job_id]["usd"] - expected) < 1e-9
    as_user(hr_user)
    r = await client.get(f"/jobs/{job_id}/ai-cost")
    assert r.status_code == 200 and r.json()["ready"] == 1 and r.json()["per_ready"] == r.json()["total"]
    att = await data.attention()
    assert [j["ai_cost"]["ready"] for j in att["jobs"] if j["job_id"] == job_id] == [1]


async def test_an_old_checklist_version_can_be_rescreened(app_id):
    await runner.run_screening(app_id)
    a = await db.get_application(app_id)
    assert a["checklist_version"] == a["job_checklist_version"] == 1
    assert "rescreen" not in await runner.allowed_actions(app_id)
    await db.update_checklist(str(a["job_id"]), Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel")], excluded=[]))
    assert (await db.get_job(str(a["job_id"])))["checklist_version"] == 2
    await runner.resume(app_id, "reject", None)
    await runner.resume(app_id, "undo", None)  # re-pauses hr_shortlist, now seeing the old version
    assert "rescreen" in await runner.allowed_actions(app_id)
    await runner.resume(app_id, "rescreen", None)
    assert (await db.get_application(app_id))["checklist_version"] == 2


async def test_tracking_registers_no_new_hook_per_block():
    from langchain_core.tracers.context import _configure_hooks
    before = len(_configure_hooks)
    for _ in range(50):
        with usage.tracked():
            pass
    assert len(_configure_hooks) == before


def test_a_cut_off_answer_still_counts():
    from types import SimpleNamespace
    with usage.tracked() as cb:
        error = RuntimeError("length")
        error.completion = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=3000, completion_tokens=4096))
        cb.on_llm_error(error, run_id=None)
    assert usage.totals(cb) == (3000, 4096)
