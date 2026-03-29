interface SpinnerProps { size?: "sm" | "md" | "lg"; }
const s: Record<string, string> = { sm: "w-3.5 h-3.5", md: "w-5 h-5", lg: "w-8 h-8" };

export function Spinner({ size = "md" }: SpinnerProps) {
  return (
    <div className="flex items-center justify-center py-12">
      <div className={`${s[size]} border-2 border-surface-2 border-t-tx-3 rounded-full animate-spin`} />
    </div>
  );
}
export default Spinner;
