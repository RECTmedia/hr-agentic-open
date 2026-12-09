export type PublicJob = {
  id: string;
  title: string;
  kualifikasi: string;
  location: string | null;
  work_schedule: string | null;
  salary: { min: number | null; max: number | null } | null;
};

export const API = process.env.NEXT_PUBLIC_API_URL;
