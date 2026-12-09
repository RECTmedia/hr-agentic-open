import { Suspense } from "react";
import { ApplyForm } from "./apply-form";

export const metadata = { title: { absolute: "Lamar lowongan" }, description: "" };

async function Form({ params }: { params: PageProps<"/karir/[id]">["params"] }) {
  const { id } = await params;
  return <ApplyForm jobId={id} />;
}

export default function Page(props: PageProps<"/karir/[id]">) {
  return (
    <div lang="id" className="flex-1 flex flex-col">
      <Suspense>
        <Form params={props.params} />
      </Suspense>
    </div>
  );
}
