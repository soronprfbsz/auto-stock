import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
  ReferenceLine,
} from "recharts";
import { BarChart3, Target, TrendingUp } from "lucide-react";
import { tradeApi } from "@/entities/trade/api";
import { portfolioApi } from "@/entities/portfolio/api";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { formatKrw } from "@/shared/lib/format-number";
import type { DailyPnl, StockStats } from "@/entities/trade/model";

const COLOR_UP = "#EF4444";
const COLOR_DOWN = "#3B82F6";
const COLOR_GOLD = "#D4A843";

const fmtAxis = (v: number) =>
  v === 0 ? "0" : new Intl.NumberFormat("ko-KR").format(v);

const fmtDate = (v: string) => {
  const p = v.split("-");
  return `${p[1]}/${p[2]}`;
};

export function Component() {
  const { data: statsData } = useQuery({
    queryKey: ["trades", "stats"],
    queryFn: () => tradeApi.getStats().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const { data: dailyPnlData } = useQuery({
    queryKey: ["trades", "daily-pnl"],
    queryFn: () => tradeApi.getDailyPnl(30).then((r) => r.data),
    refetchInterval: 60_000,
  });

  const { data: stockStatsData } = useQuery({
    queryKey: ["trades", "stats-by-stock"],
    queryFn: () => tradeApi.getStatsByStock().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
  });

  const stats = statsData;
  const dailyPnl = dailyPnlData?.items ?? [];
  const stockStats = [...(stockStatsData?.items ?? [])].sort(
    (a, b) => b.totalProfit - a.totalProfit
  );
  const initialCapital = balanceData?.initialCapital ?? 0;
  const netAsset = balanceData?.netAsset ?? 0;

  // 누적 잔고 데이터
  const balanceHistory = useMemo(() => {
    if (!dailyPnl.length || !initialCapital) return [];
    let cumulative = initialCapital;
    return dailyPnl.map((d) => {
      cumulative += d.profit;
      return { date: d.date, balance: cumulative };
    });
  }, [dailyPnl, initialCapital]);

  const totalTrades = stats?.totalTrades ?? 0;
  const winRate = stats?.winRate ?? 0;
  // 총 손익 = KIS 순자산 - 초기자금 (대시보드와 동일 로직)
  const totalProfit = initialCapital > 0 ? netAsset - initialCapital : 0;

  const winRateColor = winRate >= 50 ? "c-up" : "c-down";
  const profitColor =
    totalProfit > 0 ? "c-up" : totalProfit < 0 ? "c-down" : "text-tx-1";

  return (
    <div className="space-y-6 animate-in">
      <div>
        <h2 className="text-lg font-bold">매매 통계</h2>
        <p className="text-xs text-tx-3 mt-1">AI 자동매매 성과 분석</p>
      </div>

      {/* 성과 요약 */}
      <Card title="성과 요약">
        <div className="grid grid-cols-3 gap-4">
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-elevated">
              <BarChart3 className="w-4 h-4 text-tx-3" />
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">총 거래</p>
              <p className="text-lg font-bold num">
                {totalTrades}
                <span className="text-sm font-normal text-tx-3 ml-1">건</span>
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-elevated">
              <Target className="w-4 h-4 text-tx-3" />
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">승률</p>
              <p className={`text-lg font-bold num ${winRateColor}`}>
                {winRate.toFixed(1)}%
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-elevated">
              <TrendingUp className="w-4 h-4 text-tx-3" />
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">실현손익</p>
              <p className={`text-lg font-bold num ${profitColor}`}>
                {formatKrw(totalProfit)}
              </p>
            </div>
          </div>
        </div>
      </Card>

      {/* 차트 2열 */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* 일별 손익 */}
        <Card title="일별 실현손익 (최근 30일)">
          {dailyPnl.length === 0 ? (
            <EmptyState message="일별 손익 데이터가 없습니다" />
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={dailyPnl}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2A2A2A" vertical={false} />
                <XAxis dataKey="date" tickFormatter={fmtDate} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} />
                <YAxis domain={[(min: number) => Math.min(min, 0), (max: number) => Math.max(max, 0)]} tickFormatter={fmtAxis} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} width={80} />
                <ReferenceLine y={0} stroke="#555" strokeDasharray="3 3" />
                <Tooltip contentStyle={{ backgroundColor: "#1E1E1E", border: "1px solid #444", borderRadius: 8, fontSize: 13, padding: "8px 12px" }} labelStyle={{ color: "#ccc", marginBottom: 4 }} itemStyle={{ color: "#f0f0f0" }} formatter={(value) => [formatKrw(Number(value)), "손익"]} labelFormatter={(l) => String(l)} />
                <Bar dataKey="profit" radius={[4, 4, 0, 0]}>
                  {dailyPnl.map((entry: DailyPnl, i: number) => (
                    <Cell key={i} fill={entry.profit >= 0 ? COLOR_UP : COLOR_DOWN} fillOpacity={0.85} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>

        {/* 잔고 변동 */}
        <Card title="잔고 변동 (최근 30일)">
          {balanceHistory.length === 0 ? (
            <EmptyState message="잔고 변동 데이터가 없습니다" />
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={balanceHistory}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2A2A2A" vertical={false} />
                <XAxis dataKey="date" tickFormatter={fmtDate} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} />
                <YAxis tickFormatter={fmtAxis} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} width={90} domain={["dataMin - 50000", "dataMax + 50000"]} />
                <ReferenceLine y={initialCapital} stroke="#555" strokeDasharray="3 3" label={{ value: "초기자금", fill: "#666", fontSize: 10, position: "left" }} />
                <Tooltip contentStyle={{ backgroundColor: "#1E1E1E", border: "1px solid #444", borderRadius: 8, fontSize: 13, padding: "8px 12px" }} labelStyle={{ color: "#ccc", marginBottom: 4 }} itemStyle={{ color: "#f0f0f0" }} formatter={(value) => [formatKrw(Number(value)), "잔고"]} labelFormatter={(l) => String(l)} />
                <Line type="monotone" dataKey="balance" stroke={COLOR_GOLD} strokeWidth={2} dot={false} activeDot={{ r: 4, fill: COLOR_GOLD }} />
              </LineChart>
            </ResponsiveContainer>
          )}
        </Card>
      </div>

      {/* 종목별 성과 테이블 */}
      <Card title="종목별 성과">
        {stockStats.length === 0 ? (
          <EmptyState message="종목별 성과 데이터가 없습니다" />
        ) : (
          <div className="overflow-x-auto">
            <table className="ui-table w-full">
              <thead>
                <tr>
                  <th>종목</th>
                  <th className="text-right">거래</th>
                  <th className="text-right hidden sm:table-cell">매수 평균</th>
                  <th className="text-right hidden sm:table-cell">매도 평균</th>
                  <th className="text-right">승률</th>
                  <th className="text-right">손익</th>
                  <th className="text-center min-w-[100px] hidden md:table-cell">승/패</th>
                </tr>
              </thead>
              <tbody>
                {stockStats.map((stock: StockStats) => {
                  const profitPositive = stock.totalProfit >= 0;
                  const sellCount = stock.winCount + stock.lossCount;
                  const winRatio = sellCount > 0 ? (stock.winCount / sellCount) * 100 : 0;
                  return (
                    <tr key={stock.stockCode}>
                      <td>
                        <Link to={`/stocks/${stock.stockCode}`} className="hover:text-gold transition-colors">
                          <span className="font-medium">{stock.stockName}</span>
                          <span className="text-tx-3 text-xs ml-1.5 num">{stock.stockCode}</span>
                        </Link>
                      </td>
                      <td className="text-right num text-tx-2">
                        {stock.totalTrades}
                        <span className="text-[10px] text-tx-3 ml-0.5">건</span>
                      </td>
                      <td className="text-right num text-tx-2 hidden sm:table-cell">{formatKrw(stock.avgBuyPrice)}</td>
                      <td className="text-right num text-tx-2 hidden sm:table-cell">{formatKrw(stock.avgSellPrice)}</td>
                      <td className="text-right">
                        <Badge variant={stock.winRate >= 50 ? "success" : "danger"}>
                          {stock.winRate.toFixed(1)}%
                        </Badge>
                      </td>
                      <td className={`text-right num font-medium ${profitPositive ? "c-up" : "c-down"}`}>
                        {profitPositive ? "+" : ""}{formatKrw(stock.totalProfit)}
                      </td>
                      <td className="text-center hidden md:table-cell">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-2 bg-elevated rounded-full overflow-hidden">
                            <div className="h-full rounded-full" style={{ width: `${winRatio}%`, backgroundColor: winRatio >= 50 ? COLOR_UP : COLOR_DOWN }} />
                          </div>
                          <span className="text-[10px] text-tx-3 w-8 text-right num">
                            {stock.winCount}/{stock.lossCount}
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

export default Component;
