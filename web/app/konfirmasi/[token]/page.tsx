import { Suspense } from "react";
import { ConfirmForm } from "./confirm-form";

// Public page: no staff chrome, and the root layout's internal description must not reach candidates.
export const metadata = { title: "Konfirmasi lamaran", description: "", robots: { index: false, follow: false } };

async function Form({ params }: { params: PageProps<"/konfirmasi/[token]">["params"] }) {
  const { token } = await params;
  return <ConfirmForm token={token} />;
}

export default function Page(props: PageProps<"/konfirmasi/[token]">) {
  return (
    <div lang="id" className="flex-1 flex flex-col">
      <Suspense>
        <Form params={props.params} />
      </Suspense>
    </div>
  );
}
