// One place for stage wording, so the candidate page and the brief page cannot drift apart.
export const STAGE = {
  screening: { label: "Sedang dinilai", icon: "hourglass_top", history: "CV masuk, mulai dinilai" },
  needs_review: { label: "Perlu ditinjau", icon: "pending", history: "Selesai dinilai, menunggu ditinjau HR" },
  confirming: { label: "Menunggu konfirmasi", icon: "mark_email_unread", history: "Diminta konfirmasi minat, gaji, dan tanggal mulai" },
  shortlisted: { label: "Siap wawancara", icon: "check", history: "Disetujui: Siap wawancara" },
  withdrawn: { label: "Mundur", icon: "logout", history: "Kandidat mengundurkan diri" },
  interview_invited: { label: "Undangan dikirim", icon: "forward_to_inbox", history: "Diundang wawancara" },
  interview_booked: { label: "Wawancara terjadwal", icon: "event", history: "Wawancara terjadwal" },
  offer: { label: "Penawaran", icon: "check", history: "Ditandai untuk penawaran" },
  rejected_pending: { label: "Ditolak, belum diberi kabar", icon: "close", history: "Ditolak, menunggu diberi kabar" },
  rejected: { label: "Ditolak", icon: "close", history: "Kabar penolakan terkirim" },
} as const;

export const stageOf = (s: string) => STAGE[s as keyof typeof STAGE] ?? { label: s, icon: "pending", history: s };
