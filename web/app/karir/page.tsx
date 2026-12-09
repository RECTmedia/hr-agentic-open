import { Suspense } from "react";
import { JobList } from "./job-list";

// Public careers page: no staff chrome, and the root layout's internal description must not reach candidates.
export const metadata = { title: { absolute: "Lowongan kerja" }, description: "" };

export default function Page() {
  return (
    <div lang="id" className="flex-1 flex flex-col">
      <Suspense>
        <JobList />
      </Suspense>
    </div>
  );
}
