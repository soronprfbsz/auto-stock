import { useId } from "react";
import { Area, AreaChart, ResponsiveContainer, XAxis, YAxis } from "recharts";

interface SparklineProps {
  values: number[];
  height?: number;
  className?: string;
}

export function Sparkline({ values, height = 92, className }: SparklineProps) {
  const gradientId = useId();
  if (values.length < 2) {
    return (
      <div
        className={`flex items-center justify-center text-[11px] text-text-3 ${className ?? ""}`}
        style={{ height }}
      >
        데이터 수집 중
      </div>
    );
  }
  const data = values.map((v, i) => ({ i, v }));
  return (
    <div className={`w-full ${className ?? ""}`} style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--color-brand)" stopOpacity={0.3} />
              <stop offset="100%" stopColor="var(--color-brand)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis hide dataKey="i" />
          <YAxis hide domain={["auto", "auto"]} />
          <Area
            type="monotone"
            dataKey="v"
            stroke="var(--color-brand)"
            strokeWidth={2.5}
            fill={`url(#${gradientId})`}
            dot={false}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
