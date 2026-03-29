interface SpinnerProps { size?: "sm" | "md" | "lg"; }

const sz: Record<string, string> = { sm: "w-4 h-4", md: "w-6 h-6", lg: "w-8 h-8" };

export function Spinner({ size = "md" }: SpinnerProps) {
  return (
    <div className="flex items-center justify-center p-8">
      <div className={`${sz[size]} border-2 border-border border-t-blue rounded-full animate-spin`} />
    </div>
  );
}

export default Spinner;
