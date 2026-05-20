interface EnginePillProps {
  label: string;
  active: boolean;
}

export function EnginePill({ label, active }: EnginePillProps) {
  return (
    <span className="flex items-center gap-1.5 px-2.5 rounded-full bg-surface-2 text-[10px] font-semibold text-text-2">
      <span
        className={`w-1.5 h-1.5 rounded-full ${active ? "bg-positive" : "bg-line-strong"} ${active ? "animate-pulse" : ""}`}
        aria-hidden
      />
      {label}
    </span>
  );
}
