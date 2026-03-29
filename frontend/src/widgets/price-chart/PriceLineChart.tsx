import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Area,
  AreaChart,
} from "recharts";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { stockApi } from "@/entities/stock/api";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import dayjs from "dayjs";

interface PriceLineChartProps {
  stockCode: string;
}

const PERIODS = [
  { key: "1d", label: "1일" },
  { key: "1w", label: "1주" },
  { key: "1m", label: "1달" },
  { key: "3m", label: "3달" },
] as const;

type Period = (typeof PERIODS)[number]["key"];

function formatXAxis(datetime: string, period: Period): string {
  const d = dayjs(datetime);
  if (period === "1d") return d.format("HH:mm");
  if (period === "1w") return d.format("MM/DD");
  return d.format("MM/DD");
}

interface TooltipPayloadItem {
  value: number;
  payload: { datetime: string; price: number; volume: number };
}

function CustomTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: TooltipPayloadItem[];
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  const item = payload[0].payload;
  return (
    <div className="ui-card px-3 py-2 text-xs space-y-1 border border-border shadow-lg">
      <p className="text-tx-2">{dayjs(item.datetime).format("YYYY-MM-DD HH:mm")}</p>
      <p className="num font-semibold text-tx">{formatKrw(item.price)}</p>
      <p className="num text-tx-3">거래량 {formatQuantity(item.volume)}</p>
    </div>
  );
}

export function PriceLineChart({ stockCode }: PriceLineChartProps) {
  const [period, setPeriod] = useState<Period>("1d");

  const { data, isLoading } = useQuery({
    queryKey: ["stockChart", stockCode, period],
    queryFn: () => stockApi.getChart(stockCode, period).then((r) => r.data),
  });

  const chartData = data?.items ?? [];

  return (
    <div className="ui-card animate-in delay-2">
      {/* period tabs */}
      <div className="px-4 md:px-5 pt-4 md:pt-5 flex gap-1.5">
        {PERIODS.map((p) => (
          <button
            key={p.key}
            onClick={() => setPeriod(p.key)}
            className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
              period === p.key
                ? "bg-blue/15 text-blue"
                : "text-tx-3 hover:text-tx-2 hover:bg-elevated"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>

      {/* chart body */}
      <div className="p-4 md:p-5">
        {isLoading ? (
          <Spinner />
        ) : !chartData.length ? (
          <EmptyState message="차트 데이터가 없습니다" description="해당 기간의 시세 데이터를 수집 중입니다" />
        ) : (
          <div className="h-[300px] md:h-[360px]">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <defs>
                  <linearGradient id="priceGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#3B82F6" stopOpacity={0.25} />
                    <stop offset="100%" stopColor="#3B82F6" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="#2A2A2A" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="datetime"
                  tickFormatter={(v: string) => formatXAxis(v, period)}
                  tick={{ fill: "#737373", fontSize: 11 }}
                  axisLine={{ stroke: "#2A2A2A" }}
                  tickLine={false}
                  minTickGap={40}
                />
                <YAxis
                  domain={["auto", "auto"]}
                  tickFormatter={(v: number) => formatKrw(v).replace("₩", "")}
                  tick={{ fill: "#737373", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  width={70}
                />
                <Tooltip content={<CustomTooltip />} />
                <Area
                  type="monotone"
                  dataKey="price"
                  stroke="#3B82F6"
                  strokeWidth={2}
                  fill="url(#priceGradient)"
                  dot={false}
                  activeDot={{ r: 4, fill: "#3B82F6", stroke: "#1A1A1A", strokeWidth: 2 }}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
}

export default PriceLineChart;
