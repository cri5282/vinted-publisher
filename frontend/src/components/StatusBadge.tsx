import type { ItemStatus } from "../types";

const CONFIG: Record<
  ItemStatus,
  { label: string; bg: string; fg: string; border: string }
> = {
  new: {
    label: "Nuovo",
    bg: "var(--thread-soft)",
    fg: "var(--thread)",
    border: "transparent",
  },
  pending: {
    label: "In attesa",
    bg: "var(--warn-soft)",
    fg: "var(--warn)",
    border: "transparent",
  },
  analyzed: {
    label: "Da rivedere",
    bg: "var(--warn-soft)",
    fg: "var(--warn)",
    border: "transparent",
  },
  approved: {
    label: "Approvato",
    bg: "var(--thread-soft)",
    fg: "var(--thread)",
    border: "transparent",
  },
  draft: {
    label: "Bozza",
    bg: "var(--surface)",
    fg: "var(--ink)",
    border: "var(--line-strong)",
  },
  published: {
    label: "Pubblicato",
    bg: "var(--ok-soft)",
    fg: "var(--ok)",
    border: "transparent",
  },
  skipped: {
    label: "Saltato",
    bg: "var(--surface)",
    fg: "var(--muted)",
    border: "var(--line)",
  },
};

export function StatusBadge({ status }: { status: ItemStatus }) {
  const s = CONFIG[status] ?? CONFIG.pending;
  return (
    <span
      className="inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-bold tracking-wide"
      style={{
        backgroundColor: s.bg,
        color: s.fg,
        border: `1px solid ${s.border}`,
      }}
    >
      {s.label}
    </span>
  );
}
