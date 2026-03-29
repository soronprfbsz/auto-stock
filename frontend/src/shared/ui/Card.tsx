import React from "react";

interface CardProps {
  title?: string;
  subtitle?: string;
  className?: string;
  children: React.ReactNode;
  glow?: "cyan" | "emerald" | "rose";
}

export function Card({ title, subtitle, className = "", children, glow }: CardProps) {
  const glowClass = glow ? `glow-${glow}` : "";
  return (
    <div className={`glass-card p-5 ${glowClass} ${className}`}>
      {(title || subtitle) && (
        <div className="mb-4">
          {title && <h3 className="text-sm font-semibold text-text-secondary uppercase tracking-wider">{title}</h3>}
          {subtitle && <p className="text-xs text-text-muted mt-0.5">{subtitle}</p>}
        </div>
      )}
      {children}
    </div>
  );
}

export default Card;
