interface BadgeProps {
  variant?: "success" | "danger" | "warning" | "info" | "default" | "live";
  children?: React.ReactNode;
  label?: string;
}

const styles: Record<string, string> = {
  success: "text-lime bg-lime/10",
  danger: "text-red bg-red/10",
  warning: "text-amber bg-amber/10",
  info: "text-blue bg-blue/10",
  default: "text-tx-3 bg-surface-2",
  live: "text-lime bg-lime/10",
};

export function Badge({ variant = "default", children, label }: BadgeProps) {
  return (
    <span className={`inline-flex items-center gap-1.5 h-5 px-2 text-[11px] font-medium rounded-md ${styles[variant]}`}>
      {variant === "live" && <span className="w-1.5 h-1.5 rounded-full bg-lime pulse-dot" />}
      {children ?? label}
    </span>
  );
}

export default Badge;
