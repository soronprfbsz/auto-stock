interface SparklineProps {
  values: number[];
  height?: number;
  className?: string;
}

export function Sparkline({ values, height = 92, className }: SparklineProps) {
  if (values.length < 2) {
    return (
      <div className={`flex items-center justify-center text-[11px] text-text-3 ${className ?? ""}`} style={{ height }}>
        데이터 수집 중
      </div>
    );
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const w = 100;
  const points = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w;
    const y = height - ((v - min) / range) * height;
    return `${x},${y}`;
  });
  const linePath = `M${points.join(" L")}`;
  const areaPath = `${linePath} L${w},${height} L0,${height} Z`;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className={`w-full ${className ?? ""}`} style={{ height }}>
      <path d={areaPath} fill="color-mix(in oklab, var(--color-brand) 18%, transparent)" />
      <path d={linePath} fill="none" stroke="var(--color-brand)" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
