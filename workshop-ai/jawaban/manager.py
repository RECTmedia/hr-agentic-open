"""Versi jawaban latihan Multi-Agent: satu Manager (LangGraph) membagi tugas ke tepat dua worker.

Aplikasi memanggil build_manager(tools) setiap ada kejadian, lalu menjalankan graph dengan
{"event": ..., "application_id": ...}. Hasil akhir harus punya kunci "result".
HR tetap menyetujui semua keputusan: worker hanya merangkum, membuat link setelah HR klik
Kirim undangan, dan menyiapkan bahan wawancara setelah kandidat memesan jadwal."""
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

# kejadian -> (worker, tugas)
ROUTES = {
    "screening_saved": ("penilai_cv", "ringkas_screening"),
    "invite_approved": ("penjadwal", "link_undangan"),
    "booking_saved": ("penjadwal", "bahan_wawancara"),
}
LANE = {"rekomendasi_kuat": "Rekomendasi kuat", "perlu_dicek": "Perlu dicek", "belum_memenuhi": "Belum memenuhi syarat wajib"}


class State(TypedDict, total=False):
    event: str
    application_id: str
    worker: str
    task: str
    result: Any


def build_manager(tools):
    async def manager(state: State) -> State:
        worker, task = ROUTES[state["event"]]
        await tools.delegate(worker, task)  # tercatat di halaman Tim Agent dan jejak kerja kandidat
        return {"worker": worker, "task": task}

    async def penilai_cv(state: State) -> State:
        s = await tools.read_screening()  # hasil yang sudah disimpan; tidak menilai ulang
        if s["error"]:
            return {"result": f"{s['name']}: CV gagal dinilai, perlu dicek HR."}
        lane = LANE.get(s["lane"] or "", "Perlu dicek")
        return {"result": f"{s['name']}: {lane}, syarat wajib {s['must_met']} dari {s['must_total']}, keahlian {s['skills']}."}

    async def penjadwal(state: State) -> State:
        if state["task"] == "link_undangan":
            return {"result": await tools.booking_link()}  # sekali, setelah HR klik Kirim undangan
        return {"result": await tools.make_brief()}  # sekali, setelah booking tersimpan

    graph = StateGraph(State)
    graph.add_node("manager", manager)
    graph.add_node("penilai_cv", penilai_cv)
    graph.add_node("penjadwal", penjadwal)
    # Kalau aplikasi sudah mengisi "worker" (booking tersimpan), worker yang menunggu langsung melanjutkan tanpa Manager.
    graph.add_conditional_edges(START, lambda s: s.get("worker") or "manager", ["manager", "penilai_cv", "penjadwal"])
    graph.add_conditional_edges("manager", lambda s: s["worker"], ["penilai_cv", "penjadwal"])
    graph.add_edge("penilai_cv", END)
    graph.add_edge("penjadwal", END)
    return graph.compile()
