import type { ReactNode } from "react";
import { ChatWidget } from "./chat-widget";

export default function KarirLayout({ children }: { children: ReactNode }) {
  return (
    <>
      {children}
      <ChatWidget />
    </>
  );
}
