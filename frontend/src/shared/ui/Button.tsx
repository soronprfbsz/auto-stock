interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "danger" | "secondary" | "ghost";
  size?: "sm" | "md";
  children: React.ReactNode;
}

const v: Record<string, string> = {
  primary: "bg-brand text-white hover:bg-brand/90",
  danger: "bg-up text-white hover:bg-up/90",
  secondary: "bg-surface-2 text-text-2 hover:text-text border border-line",
  ghost: "text-text-2 hover:text-text hover:bg-surface-2",
};

const s: Record<string, string> = {
  sm: "h-7 px-3 text-xs",
  md: "h-8 px-4 text-sm",
};

export function Button({ variant = "primary", size = "md", className = "", children, disabled, ...props }: ButtonProps) {
  return (
    <button
      className={`inline-flex items-center justify-center gap-1.5 font-medium rounded-lg transition-colors disabled:opacity-40 disabled:pointer-events-none ${v[variant]} ${s[size]} ${className}`}
      disabled={disabled}
      {...props}
    >
      {children}
    </button>
  );
}

export default Button;
