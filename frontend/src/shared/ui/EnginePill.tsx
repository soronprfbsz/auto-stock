interface EnginePillProps {
  label: string;
  active: boolean;
}

export function EnginePill({ label, active }: EnginePillProps) {
  return (
    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-surface-2 text-[11px] font-semibold text-text-2">
      <span
        className={`w-1.5 h-1.5 rounded-full ${active ? "bg-positive" : "bg-line-strong"} ${active ? "animate-pulse" : ""}`}
        aria-hidden
      />
      {label}
    </span>
  );
}
