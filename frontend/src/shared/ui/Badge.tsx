import React from "react";

interface BadgeProps {
  variant?: "success" | "danger" | "warning" | "info" | "default" | "live";
  children?: React.ReactNode;
  /** @deprecated children을 사용하세요 */
  label?: string;
  className?: string;
}

const variants = {
  success: "bg-profit/10 text-profit border-profit/20",
  danger: "bg-loss/10 text-loss border-loss/20",
  warning: "bg-warning/10 text-warning border-warning/20",
  info: "bg-accent/10 text-accent border-accent/20",
  default: "bg-elevated/50 text-text-secondary border-border",
  live: "bg-profit/10 text-profit border-profit/20",
};

export function Badge({ variant = "default", children, label, className = "" }: BadgeProps) {
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 text-xs font-medium rounded-full border ${variants[variant]} ${className}`}>
      {variant === "live" && <span className="w-1.5 h-1.5 rounded-full bg-profit animate-pulse-glow" />}
      {children ?? label}
    </span>
  );
}

export default Badge;
