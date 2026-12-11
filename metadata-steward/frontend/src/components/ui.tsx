import { Inbox } from "lucide-react";

export function Loading() {
  return (
    <div className="loading">
      <div className="spinner" />
    </div>
  );
}

export function EmptyState({ text }: { text: string }) {
  return (
    <div className="empty">
      <Inbox />
      <div>{text}</div>
    </div>
  );
}
