"""Latihan Multi-Agent: bangun Manager yang membagi tugas ke dua worker.

Aplikasi memanggil build_manager(tools) setiap ada kejadian dan menjalankan graph dengan
{"event": ..., "application_id": ...}. Isi tiga fungsi bertanda LATIHAN. Selama belum selesai,
halaman Tim Agent menampilkan worker "Gagal" dan aplikasi memakai cadangan, jadi alur tetap jalan.

Alat yang tersedia (semua async):
  tools.delegate(worker, task)  catat bahwa Manager menyerahkan tugas ke worker
  tools.read_screening()        hasil penilaian CV yang sudah tersimpan (dict: name, lane, must_met, must_total, skills, error)
  tools.booking_link()          link undangan wawancara (str)
  tools.make_brief()            bahan wawancara
Jawaban lengkap ada di ../jawaban/manager.py. Coba dulu sendiri bersama Claude."""
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

ROUTES = {
    "screening_saved": ("penilai_cv", "ringkas_screening"),
    "invite_approved": ("penjadwal", "link_undangan"),
    "booking_saved": ("penjadwal", "bahan_wawancara"),
}


class State(TypedDict, total=False):
    event: str
    application_id: str
    worker: str
    task: str
    result: Any


def build_manager(tools):
    async def manager(state: State) -> State:
        # LATIHAN 1: pilih worker dan tugas dari ROUTES, catat dengan tools.delegate, lalu kembalikan {"worker", "task"}
        raise NotImplementedError

    async def penilai_cv(state: State) -> State:
        # LATIHAN 2: baca tools.read_screening() dan kembalikan {"result": ringkasan satu kalimat}
        raise NotImplementedError

    async def penjadwal(state: State) -> State:
        # LATIHAN 3: untuk "link_undangan" panggil tools.booking_link(), selain itu tools.make_brief(); kembalikan {"result": ...}
        raise NotImplementedError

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
