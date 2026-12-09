"use client";

import { useState } from "react";
import { api, apiMessage } from "@/lib/api";

export function Notes({ applicationId, initial, canEdit }: { applicationId: string; initial: string; canEdit: boolean }) {
  const [notes, setNotes] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(initial);
  const [error, setError] = useState<string | null>(null);

  const dirty = notes !== saved;

  async function save() {
    if (saving) return;
    setSaving(true);
    setError(null);
    try {
      await api(`/applications/${applicationId}/interview-notes`, { method: "PUT", body: JSON.stringify({ notes }) });
      setSaved(notes);
    } catch (e) {
      setError(apiMessage(e));
    }
    setSaving(false);
  }

  return (
    <section aria-labelledby="notes" className="card p-6 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label id="notes" htmlFor="notes-text" className="text-xl font-semibold">Catatan</label>
        {canEdit && (
          <p role="status" aria-live="polite" className={`chip${dirty ? " chip-clay" : notes ? " chip-teal" : ""}`}>
            {saving ? "Menyimpan…" : dirty ? (<><span className="ms sm" aria-hidden="true">edit</span>Belum disimpan</>) : notes ? (<><span className="ms sm" aria-hidden="true">cloud_done</span>Tersimpan</>) : "Belum ada catatan"}
          </p>
        )}
      </div>
      <textarea
        id="notes-text"
        rows={7}
        maxLength={5000}
        className="field"
        value={notes}
        readOnly={!canEdit}
        placeholder={canEdit ? "Catatan Anda disimpan bersama data kandidat." : undefined}
        onChange={(e) => setNotes(e.target.value)}
      />
      {canEdit && (
        // Ghost: the decision box holds this page's one primary button.
        <button type="button" className="btn btn-ghost w-full" disabled={saving || !dirty} onClick={save}>
          <span className="ms" aria-hidden="true">save</span>{saving ? "Menyimpan…" : "Simpan catatan"}
        </button>
      )}
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
    </section>
  );
}
