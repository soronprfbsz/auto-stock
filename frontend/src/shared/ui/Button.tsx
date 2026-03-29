import React from "react";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "danger" | "secondary" | "ghost";
  size?: "sm" | "md" | "lg";
  children: React.ReactNode;
}

const variants = {
  primary: "bg-accent/10 text-accent border border-accent/30 hover:bg-accent/20 hover:border-accent/50 hover:shadow-[0_0_20px_rgba(6,182,212,0.15)]",
  danger: "bg-loss/10 text-loss border border-loss/30 hover:bg-loss/20 hover:border-loss/50 hover:shadow-[0_0_20px_rgba(244,63,94,0.15)]",
  secondary: "bg-elevated/50 text-text-secondary border border-border hover:bg-elevated hover:text-text-primary",
  ghost: "text-text-secondary hover:text-text-primary hover:bg-elevated/50",
};

const sizes = {
  sm: "px-3 py-1.5 text-xs",
  md: "px-4 py-2 text-sm",
  lg: "px-6 py-2.5 text-base",
};

export function Button({ variant = "primary", size = "md", className = "", children, disabled, ...props }: ButtonProps) {
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 font-medium rounded-lg transition-all duration-200 disabled:opacity-40 disabled:cursor-not-allowed ${variants[variant]} ${sizes[size]} ${className}`}
      disabled={disabled}
      {...props}
    >
      {children}
    </button>
  );
}

export default Button;
