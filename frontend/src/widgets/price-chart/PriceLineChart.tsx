import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Line,
  LineChart,
} from "recharts";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { stockApi } from "@/entities/stock/api/stockApi";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import { WS_BASE_URL } from "@/shared/config/constants";
import type { ChartPoint } from "@/entities/stock/model/types";
import dayjs from "dayjs";

interface PriceLineChartProps {
  stockCode: string;
}

const PERIODS = [
  { key: "1d", label: "1일" },
  { key: "tick", label: "틱" },
  { key: "1w", label: "1주" },
  { key: "1m", label: "1달" },
  { key: "3m", label: "3달" },
] as const;

type Period = (typeof PERIODS)[number]["key"];

const MAX_POINTS: Record<Period, number> = {
  "1d": 500,
  "tick": 1500,
  "1w": 7,
  "1m": 30,
  "3m": 90,
};

const DISPLAY_POINTS: Record<Period, number> = {
  "1d": 500,
  "tick": 700,
  "1w": 7,
  "1m": 30,
  "3m": 90,
};

function sortAndMergePoints(points: ChartPoint[]): ChartPoint[] {
  const merged = new Map<string, ChartPoint>();
  for (const point of points) merged.set(point.datetime, point);
  return [...merged.values()].sort((a, b) => dayjs(a.datetime).valueOf() - dayjs(b.datetime).valueOf());
}

function samplePoints(points: ChartPoint[], limit: number): ChartPoint[] {
  if (points.length <= limit) return points;
  const lastIndex = points.length - 1;
  const step = lastIndex / (limit - 1);
  const sampled: ChartPoint[] = [];
  for (let i = 0; i < limit; i += 1) {
    sampled.push(points[Math.round(i * step)]);
  }
  return sampled;
}

function formatXAxis(datetime: string, period: Period): string {
  const d = dayjs(datetime);
  if (period === "tick") return d.format("HH:mm:ss");
  if (period === "1d") return d.format("HH:mm");
  return d.format("MM/DD");
}

function mergeRealtimePoint(prev: ChartPoint[], nextPoint: ChartPoint, period: Period): ChartPoint[] {
  if (period === "tick") {
    const updated = sortAndMergePoints([...prev, nextPoint]);
    return updated.length > MAX_POINTS[period]
      ? updated.slice(-MAX_POINTS[period])
      : updated;
  }

  const minuteKey = dayjs(nextPoint.datetime).startOf("minute").toISOString();
  const nextMinutePoint: ChartPoint = {
    datetime: minuteKey,
    price: nextPoint.price,
    volume: nextPoint.volume,
  };

  const updated = [...prev];
  const last = updated.at(-1);
  if (last && dayjs(last.datetime).startOf("minute").toISOString() === minuteKey) {
    updated[updated.length - 1] = {
      datetime: minuteKey,
      price: nextPoint.price,
      volume: Math.max(last.volume, nextPoint.volume),
    };
  } else {
    updated.push(nextMinutePoint);
  }

  return updated.length > MAX_POINTS[period]
    ? updated.slice(-MAX_POINTS[period])
    : updated;
}

interface TooltipPayloadItem {
  value: number;
  payload: ChartPoint;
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
  const [liveData, setLiveData] = useState<ChartPoint[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const tickSessionStartedAtRef = useRef<string | null>(null);

  // 초기 차트 데이터 로드
  const { data, isLoading } = useQuery({
    queryKey: ["stockChart", stockCode, period],
    queryFn: () => stockApi.getChart(stockCode, period).then((r) => r.data),
    enabled: period !== "tick",
  });

  // 기간별 초기 데이터 반영
  useEffect(() => {
    if (period === "tick") {
      setLiveData([]);
      return;
    }

    if (data?.items) {
      setLiveData(sortAndMergePoints(data.items));
    }
  }, [data, period]);

  // 1일/틱 차트에서만 WebSocket 실시간 업데이트
  useEffect(() => {
    if (period !== "1d" && period !== "tick") {
      setWsConnected(false);
      return;
    }

    if (period === "tick") {
      tickSessionStartedAtRef.current = dayjs().toISOString();
      setLiveData([]);
    }

    const ws = new WebSocket(`${WS_BASE_URL}/ticks`);
    wsRef.current = ws;

    ws.onopen = () => setWsConnected(true);
    ws.onclose = () => setWsConnected(false);
    ws.onerror = () => setWsConnected(false);

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.stock_code !== stockCode) return;

        const time = msg.time || "";
        const today = dayjs().format("YYYY-MM-DD");
        const datetime = time.length >= 6
          ? `${today}T${time.slice(0, 2)}:${time.slice(2, 4)}:${time.slice(4, 6)}+09:00`
          : new Date().toISOString();

        const newPoint: ChartPoint = {
          datetime,
          price: Number(msg.current_price),
          volume: Number(msg.volume || 0),
        };

        setLiveData((prev) => {
          if (
            period === "tick"
            && tickSessionStartedAtRef.current
            && dayjs(newPoint.datetime).isBefore(dayjs(tickSessionStartedAtRef.current))
          ) {
            return prev;
          }
          return mergeRealtimePoint(prev, newPoint, period);
        });
      } catch {
        /* ignore */
      }
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [stockCode, period]);

  const handlePeriodChange = useCallback((p: Period) => {
    setPeriod(p);
    setLiveData([]);
  }, []);

  const chartData = useMemo(
    () => samplePoints(liveData, DISPLAY_POINTS[period]),
    [liveData, period],
  );

  return (
    <div className="ui-card animate-in delay-2">
      {/* period tabs + live indicator */}
      <div className="px-4 md:px-5 pt-4 md:pt-5 flex items-center gap-2">
        <div className="flex gap-1.5">
          {PERIODS.map((p) => (
            <button
              key={p.key}
              onClick={() => handlePeriodChange(p.key)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
                period === p.key
                  ? "bg-gold/15 text-gold"
                  : "text-tx-3 hover:text-tx-2 hover:bg-elevated"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
        {(period === "1d" || period === "tick") && (
          <Badge variant={wsConnected ? "live" : "default"} className="ml-auto">
            {wsConnected ? "실시간" : "오프라인"}
          </Badge>
        )}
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
              <LineChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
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
                  yAxisId="price"
                  domain={["auto", "auto"]}
                  tickFormatter={(v: number) => formatKrw(v).replace("₩", "")}
                  tick={{ fill: "#737373", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  width={70}
                />
                <Tooltip content={<CustomTooltip />} />
                <Line
                  yAxisId="price"
                  type="monotone"
                  dataKey="price"
                  stroke="#D4A843"
                  strokeWidth={2}
                  dot={false}
                  activeDot={{ r: 4, fill: "#D4A843", stroke: "#1A1A1A", strokeWidth: 2 }}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
}

export default PriceLineChart;
