interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "danger" | "secondary" | "ghost";
  size?: "sm" | "md";
  children: React.ReactNode;
}

const variants: Record<string, string> = {
  primary: "bg-blue text-white hover:bg-blue/90",
  danger: "bg-red/10 text-red border border-red/20 hover:bg-red/20",
  secondary: "bg-surface-2 text-tx-2 hover:text-tx hover:bg-surface-2/80",
  ghost: "text-tx-3 hover:text-tx hover:bg-surface-2/50",
};

const sizes: Record<string, string> = {
  sm: "h-7 px-2.5 text-xs rounded-md",
  md: "h-8 px-3.5 text-sm rounded-lg",
};

export function Button({ variant = "primary", size = "md", className = "", children, disabled, ...props }: ButtonProps) {
  return (
    <button
      className={`inline-flex items-center justify-center gap-1.5 font-medium transition-colors disabled:opacity-40 disabled:pointer-events-none ${variants[variant]} ${sizes[size]} ${className}`}
      disabled={disabled}
      {...props}
    >
      {children}
    </button>
  );
}

export default Button;
