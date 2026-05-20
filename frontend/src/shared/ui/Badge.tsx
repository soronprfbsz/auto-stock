import type { CSSProperties, ReactNode } from "react";

interface BadgeProps {
  variant?: "success" | "danger" | "warning" | "info" | "default" | "live";
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
}

const v: Record<string, string> = {
  success: "bg-positive/15 text-positive",
  danger: "bg-up/15 text-up",
  warning: "bg-warning/15 text-warning",
  info: "bg-brand/15 text-brand",
  default: "bg-surface-2 text-text-3",
  live: "bg-positive/15 text-positive",
};

export function Badge({ variant = "default", children, className = "", style }: BadgeProps) {
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs font-medium rounded-md ${v[variant]} ${className}`} style={style}>
      {variant === "live" && <span className="w-1.5 h-1.5 rounded-full bg-positive animate-pulse" />}
      {children}
    </span>
  );
}

export default Badge;
