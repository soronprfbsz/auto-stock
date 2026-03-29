interface SpinnerProps {
  size?: "sm" | "md" | "lg";
}

const sizes = {
  sm: "w-4 h-4",
  md: "w-6 h-6",
  lg: "w-10 h-10",
};

export function Spinner({ size = "md" }: SpinnerProps) {
  return (
    <div className="flex items-center justify-center p-8">
      <div className={`${sizes[size]} border-2 border-elevated border-t-accent rounded-full animate-spin`} />
    </div>
  );
}

export default Spinner;
