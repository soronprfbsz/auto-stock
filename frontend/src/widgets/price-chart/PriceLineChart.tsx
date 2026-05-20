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
import { stockApi, type ChartPoint } from "@/entities/stock";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import { WS_BASE_URL } from "@/shared/config/constants";
import dayjs from "dayjs";

interface PriceLineChartProps {
  stockCode: string;
}

const PERIODS = [
  { key: "1d", label: "1일" },
  { key: "1w", label: "1주" },
  { key: "1m", label: "1달" },
  { key: "1y", label: "1년" },
  { key: "custom", label: "기간" },
] as const;

type Period = (typeof PERIODS)[number]["key"];

const MAX_POINTS: Record<Period, number> = {
  "1d": 500,
  "1w": 7,
  "1m": 30,
  "1y": 60,
  custom: 500,
};

const DISPLAY_POINTS: Record<Period, number> = {
  "1d": 500,
  "1w": 7,
  "1m": 30,
  "1y": 60,
  custom: 500,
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
  if (period === "1d") return d.format("HH:mm");
  if (period === "1y") return d.format("YY/MM");
  return d.format("MM/DD");
}

function mergeRealtimePoint(prev: ChartPoint[], nextPoint: ChartPoint, period: Period): ChartPoint[] {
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
    <div className="ui-card px-3 py-2 text-xs space-y-1 border border-line shadow-lg">
      <p className="text-text-2">{dayjs(item.datetime).format("YYYY-MM-DD HH:mm")}</p>
      <p className="num font-semibold text-text">{formatKrw(item.price)}</p>
      <p className="num text-text-3">거래량 {formatQuantity(item.volume)}</p>
    </div>
  );
}

export function PriceLineChart({ stockCode }: PriceLineChartProps) {
  const [period, setPeriod] = useState<Period>("1d");
  const [liveData, setLiveData] = useState<ChartPoint[]>([]);
  const [wsConnected, setWsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  const [selectedDate, setSelectedDate] = useState<string>(() => dayjs().format("YYYY-MM-DD"));
  const [range, setRange] = useState<{ from: string; to: string }>(() => ({
    from: dayjs().subtract(1, "month").format("YYYY-MM-DD"),
    to: dayjs().format("YYYY-MM-DD"),
  }));
  const isToday = selectedDate === dayjs().format("YYYY-MM-DD");

  // 초기 차트 데이터 로드
  const { data, isLoading } = useQuery({
    queryKey: ["stockChart", stockCode, period, selectedDate, range.from, range.to],
    queryFn: () => {
      if (period === "custom") {
        return stockApi.getChart(stockCode, "custom", { from: range.from, to: range.to }).then((r) => r.data);
      }
      if (period === "1d" && !isToday) {
        return stockApi.getChart(stockCode, "1d", { date: selectedDate }).then((r) => r.data);
      }
      return stockApi.getChart(stockCode, period).then((r) => r.data);
    },
  });

  // 기간별 초기 데이터 반영
  useEffect(() => {
    if (data?.items) {
      setLiveData(sortAndMergePoints(data.items));
    }
  }, [data, period]);

  // 1일 차트에서만 WebSocket 실시간 업데이트
  useEffect(() => {
    if (period !== "1d" || !isToday) {
      setWsConnected(false);
      return;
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

        setLiveData((prev) => mergeRealtimePoint(prev, newPoint, period));
      } catch {
        /* ignore */
      }
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [stockCode, period, isToday]);

  const handlePeriodChange = useCallback((p: Period) => {
    setPeriod(p);
    setLiveData([]);
    if (p === "1d") setSelectedDate(dayjs().format("YYYY-MM-DD"));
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
                  ? "bg-brand/15 text-brand"
                  : "text-text-3 hover:text-text-2 hover:bg-surface-2"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
        {period === "1d" && (
          <div className="flex items-center gap-1 ml-2">
            <button
              onClick={() => setSelectedDate((d) => dayjs(d).subtract(1, "day").format("YYYY-MM-DD"))}
              className="px-1.5 py-1 rounded text-text-3 hover:text-text hover:bg-surface-2"
              aria-label="이전 날짜"
            >
              ◀
            </button>
            <input
              type="date"
              value={selectedDate}
              max={dayjs().format("YYYY-MM-DD")}
              onChange={(e) => setSelectedDate(e.target.value)}
              className="bg-surface-2 text-text-2 text-xs rounded px-2 py-1 border border-line"
            />
            <button
              onClick={() => setSelectedDate((d) => {
                const next = dayjs(d).add(1, "day");
                return next.isAfter(dayjs(), "day") ? d : next.format("YYYY-MM-DD");
              })}
              disabled={isToday}
              className="px-1.5 py-1 rounded text-text-3 hover:text-text hover:bg-surface-2 disabled:opacity-30"
              aria-label="다음 날짜"
            >
              ▶
            </button>
          </div>
        )}
        {period === "custom" && (
          <div className="flex items-center gap-1 ml-2">
            <input
              type="date"
              value={range.from}
              max={range.to}
              onChange={(e) => setRange((r) => ({ ...r, from: e.target.value }))}
              className="bg-surface-2 text-text-2 text-xs rounded px-2 py-1 border border-line"
            />
            <span className="text-text-3 text-xs">~</span>
            <input
              type="date"
              value={range.to}
              min={range.from}
              max={dayjs().format("YYYY-MM-DD")}
              onChange={(e) => setRange((r) => ({ ...r, to: e.target.value }))}
              className="bg-surface-2 text-text-2 text-xs rounded px-2 py-1 border border-line"
            />
          </div>
        )}
        {period === "1d" && isToday && (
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
