-- Review lane is computed by code from the per-item results (api/app/ai/lane.py).
alter table applications
  add column lane text check (lane in ('rekomendasi_kuat', 'perlu_dicek', 'belum_memenuhi')),
  add column lane_reasons jsonb;  -- ids of the must items not met, in checklist order
