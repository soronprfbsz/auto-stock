interface BadgeProps {
  variant?: "success" | "danger" | "warning" | "info" | "default" | "live";
  children: React.ReactNode;
  className?: string;
}

const v: Record<string, string> = {
  success: "bg-green/15 text-green",
  danger: "bg-red/15 text-red",
  warning: "bg-amber/15 text-amber",
  info: "bg-blue/15 text-blue",
  default: "bg-elevated text-tx-3",
  live: "bg-green/15 text-green",
};

export function Badge({ variant = "default", children, className = "" }: BadgeProps) {
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs font-medium rounded-md ${v[variant]} ${className}`}>
      {variant === "live" && <span className="w-1.5 h-1.5 rounded-full bg-green animate-pulse" />}
      {children}
    </span>
  );
}

export default Badge;
