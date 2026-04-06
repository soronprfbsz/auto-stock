import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { BarChart, Bar, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell, ReferenceLine } from "recharts";
import { BarChart3, Target, TrendingUp } from "lucide-react";
import { tradeApi } from "@/entities/trade/api";
import { portfolioApi } from "@/entities/portfolio/api";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { formatKrw } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import type { DailyPnl, StockStats } from "@/entities/trade/model";
import { getStrategyLabel } from "@/shared/lib/strategy-label";

const COLOR_UP = "#EF4444";
const COLOR_DOWN = "#3B82F6";
const COLOR_GOLD = "#D4A843";
const fmtAxis = (v: number) => v === 0 ? "0" : new Intl.NumberFormat("ko-KR").format(v);
const fmtDate = (v: string) => { const p = v.split("-"); return `${p[1]}/${p[2]}`; };
type StrategyFilter = "all" | "scalping" | "swing" | "swing_rsi_momentum" | "closing_price" | "breakout";

const STRATEGY_FILTERS: { key: StrategyFilter; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "scalping", label: "스캘핑" },
  { key: "swing", label: "스윙(공시)" },
  { key: "swing_rsi_momentum", label: "스윙(RSI)" },
  { key: "closing_price", label: "Dante" },
  { key: "breakout", label: "종가돌파추격" },
];

export function StatsContent() {
  const [strategyFilter, setStrategyFilter] = useState<StrategyFilter>("all");
  const strategyType = strategyFilter === "all" ? undefined : strategyFilter;

  const { data: statsData } = useQuery({
    queryKey: ["trades", "stats", strategyFilter],
    queryFn: () => tradeApi.getStats(strategyType).then((r) => r.data),
    refetchInterval: 60_000,
  });
  const { data: dailyPnlData } = useQuery({
    queryKey: ["trades", "daily-pnl", strategyFilter],
    queryFn: () => tradeApi.getDailyPnl(30, strategyType).then((r) => r.data),
    refetchInterval: 60_000,
  });
  const { data: stockStatsData } = useQuery({
    queryKey: ["trades", "stats-by-stock", strategyFilter],
    queryFn: () => tradeApi.getStatsByStock(undefined, strategyType).then((r) => r.data),
    refetchInterval: 60_000,
  });
  const { data: balanceData } = useQuery({ queryKey: ["portfolio", "balance"], queryFn: () => portfolioApi.getBalance().then((r) => r.data) });

  const stats = statsData;
  const dailyPnl = dailyPnlData?.items ?? [];
  const stockStats = [...(stockStatsData?.items ?? [])].sort((a, b) => b.totalProfit - a.totalProfit);
  const netAsset = balanceData?.netAsset ?? 0;

  const balanceHistory = useMemo(() => {
    if (!dailyPnl.length || !netAsset) return [];
    let cumulative = netAsset - dailyPnl.reduce((sum, d) => sum + d.profit, 0);
    return dailyPnl.map((d) => { cumulative += d.profit; return { date: d.date, balance: cumulative }; });
  }, [dailyPnl, netAsset]);

  const totalTrades = stats?.totalTrades ?? 0;
  const winRate = stats?.winRate ?? 0;
  const totalProfit = stats?.totalProfit ?? 0;
  const winRateColor = winRate >= 50 ? "c-up" : "c-down";
  const profitColor = getPnlClass(totalProfit, "text-tx-1");

  return (
    <div className="space-y-4">
      <Card title="전략 필터">
        <div className="flex flex-wrap gap-2">
          {STRATEGY_FILTERS.map((filter) => (
            <button
              key={filter.key}
              type="button"
              onClick={() => setStrategyFilter(filter.key)}
              className={`px-3 py-1.5 text-xs rounded-md transition-colors ${
                strategyFilter === filter.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"
              }`}
            >
              {filter.label}
            </button>
          ))}
        </div>
      </Card>

      <Card title="성과 요약">
        <div className="grid grid-cols-3 gap-4">
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-elevated"><BarChart3 className="w-4 h-4 text-tx-3" /></div>
            <div><p className="text-xs text-tx-3 mb-1">총 거래</p><p className="text-lg font-bold num">{totalTrades}<span className="text-sm font-normal text-tx-3 ml-1">건</span></p></div>
          </div>
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-elevated"><Target className="w-4 h-4 text-tx-3" /></div>
            <div><p className="text-xs text-tx-3 mb-1">승률</p><p className={`text-lg font-bold num ${winRateColor}`}>{winRate.toFixed(1)}%</p></div>
          </div>
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-elevated"><TrendingUp className="w-4 h-4 text-tx-3" /></div>
            <div><p className="text-xs text-tx-3 mb-1">총손익</p><p className={`text-lg font-bold num ${profitColor}`}>{formatKrw(totalProfit)}</p></div>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card title="일별 실현손익 (최근 30일)">
          {dailyPnl.length === 0 ? <EmptyState message="데이터 없음" /> : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={dailyPnl}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2A2A2A" vertical={false} />
                <XAxis dataKey="date" tickFormatter={fmtDate} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} />
                <YAxis domain={[(min: number) => Math.min(min, 0), (max: number) => Math.max(max, 0)]} tickFormatter={fmtAxis} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} width={80} />
                <ReferenceLine y={0} stroke="#555" strokeDasharray="3 3" />
                <Tooltip contentStyle={{ backgroundColor: "#1E1E1E", border: "1px solid #444", borderRadius: 8, fontSize: 13, padding: "8px 12px" }} labelStyle={{ color: "#ccc", marginBottom: 4 }} itemStyle={{ color: "#f0f0f0" }} formatter={(value) => [formatKrw(Number(value)), "손익"]} labelFormatter={(l) => String(l)} />
                <Bar dataKey="profit" radius={[4, 4, 0, 0]}>{dailyPnl.map((entry: DailyPnl, i: number) => <Cell key={i} fill={entry.profit >= 0 ? COLOR_UP : COLOR_DOWN} fillOpacity={0.85} />)}</Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>
        <Card title="잔고 변동 (최근 30일)">
          {balanceHistory.length === 0 ? <EmptyState message="데이터 없음" /> : (
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={balanceHistory}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2A2A2A" vertical={false} />
                <XAxis dataKey="date" tickFormatter={fmtDate} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} />
                <YAxis tickFormatter={fmtAxis} tick={{ fill: "#888", fontSize: 11 }} axisLine={{ stroke: "#2A2A2A" }} tickLine={false} width={90} domain={["dataMin - 50000", "dataMax + 50000"]} />
                {balanceHistory.length > 0 && <ReferenceLine y={balanceHistory[0].balance} stroke="#555" strokeDasharray="3 3" label={{ value: "시작잔고", fill: "#666", fontSize: 10, position: "left" }} />}
                <Tooltip contentStyle={{ backgroundColor: "#1E1E1E", border: "1px solid #444", borderRadius: 8, fontSize: 13, padding: "8px 12px" }} labelStyle={{ color: "#ccc", marginBottom: 4 }} itemStyle={{ color: "#f0f0f0" }} formatter={(value) => [formatKrw(Number(value)), "잔고"]} labelFormatter={(l) => String(l)} />
                <Line type="monotone" dataKey="balance" stroke={COLOR_GOLD} strokeWidth={2} dot={false} activeDot={{ r: 4, fill: COLOR_GOLD }} />
              </LineChart>
            </ResponsiveContainer>
          )}
        </Card>
      </div>

      <Card title="종목별 성과">
        {stockStats.length === 0 ? <EmptyState message="데이터 없음" /> : (
          <div className="overflow-x-auto">
            <table className="ui-table w-full">
              <thead><tr>
                <th>종목</th><th className="text-center">전략</th><th className="text-right">거래</th>
                <th className="text-right hidden sm:table-cell">매수 평균</th><th className="text-right hidden sm:table-cell">매도 평균</th>
                <th className="text-right">승률</th><th className="text-right">손익</th>
                <th className="text-center min-w-[100px] hidden md:table-cell">승/패</th>
              </tr></thead>
              <tbody>
                {stockStats.map((stock: StockStats) => {
                  const pos = stock.totalProfit >= 0;
                  const sc = stock.winCount + stock.lossCount;
                  const wr = sc > 0 ? (stock.winCount / sc) * 100 : 0;
                  return (
                    <tr key={stock.stockCode}>
                      <td><Link to={`/stocks/${stock.stockCode}`} className="hover:text-gold transition-colors"><span className="font-medium">{stock.stockName}</span><span className="text-tx-3 text-xs ml-1.5 num">{stock.stockCode}</span></Link></td>
                      <td className="text-center">{stock.strategyType && <Badge variant="default">{getStrategyLabel(stock.strategyType)}</Badge>}</td>
                      <td className="text-right num text-tx-2">{stock.totalTrades}<span className="text-[10px] text-tx-3 ml-0.5">건</span></td>
                      <td className="text-right num text-tx-2 hidden sm:table-cell">{formatKrw(stock.avgBuyPrice)}</td>
                      <td className="text-right num text-tx-2 hidden sm:table-cell">{formatKrw(stock.avgSellPrice)}</td>
                      <td className="text-right"><Badge variant={stock.winRate >= 50 ? "success" : "danger"}>{stock.winRate.toFixed(1)}%</Badge></td>
                      <td className={`text-right num font-medium ${pos ? "c-up" : "c-down"}`}>{pos ? "+" : ""}{formatKrw(stock.totalProfit)}</td>
                      <td className="text-center hidden md:table-cell">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-2 bg-elevated rounded-full overflow-hidden"><div className="h-full rounded-full" style={{ width: `${wr}%`, backgroundColor: wr >= 50 ? COLOR_UP : COLOR_DOWN }} /></div>
                          <span className="text-[10px] text-tx-3 w-8 text-right num">{stock.winCount}/{stock.lossCount}</span>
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
