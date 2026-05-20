import { useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { BarChart, Bar, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell, ReferenceLine } from "recharts";
import { BarChart3, Target, TrendingUp } from "lucide-react";
import { tradeApi, type DailyPnl, type StockStats } from "@/entities/trade";
import { portfolioApi } from "@/entities/portfolio";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyFilterChips } from "@/shared/ui/StrategyFilterChips";
import { formatKrw, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { useStrategyFilter } from "@/shared/hooks/useStrategyFilter";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import { dateRangeToParams, type DateRange } from "@/shared/ui/DateRangeFilter";
import usePagination from "@/shared/hooks/usePagination";
import { PaginationControls } from "@/shared/ui/PaginationControls";

const COLOR_UP = "#EF4444";
const COLOR_DOWN = "#3B82F6";
const COLOR_GOLD = "#D4A843";
const fmtAxis = (v: number) => v === 0 ? "0" : new Intl.NumberFormat("ko-KR").format(v);
const fmtDate = (v: string) => { const p = v.split("-"); return `${p[1]}/${p[2]}`; };

interface StatsContentProps {
  dateRange: DateRange;
}

export function StatsContent({ dateRange }: StatsContentProps) {
  const { strategies, excluded, toggle, resetAll, strategyTypeParam } = useStrategyFilter();
  const { page, perPage, handleNextPage, handlePrevPage, handleGoToPage } = usePagination(10);
  const dateParams = dateRangeToParams(dateRange);

  const { data: statsData } = useQuery({
    queryKey: ["trades", "stats", strategyTypeParam, dateRange.from, dateRange.to],
    queryFn: () => tradeApi.getStats({ strategyType: strategyTypeParam, ...dateParams }).then((r) => r.data),
    refetchInterval: 60_000,
  });
  const { data: dailyPnlData } = useQuery({
    queryKey: ["trades", "daily-pnl", strategyTypeParam],
    queryFn: () => tradeApi.getDailyPnl(30, strategyTypeParam).then((r) => r.data),
    refetchInterval: 60_000,
  });
  const { data: stockStatsData } = useQuery({
    queryKey: ["trades", "stats-by-stock", strategyTypeParam, dateRange.from, dateRange.to],
    queryFn: () => tradeApi.getStatsByStock({ strategyType: strategyTypeParam, ...dateParams }).then((r) => r.data),
    refetchInterval: 60_000,
  });
  const { data: balanceData } = useQuery({ queryKey: ["portfolio", "balance"], queryFn: () => portfolioApi.getBalance().then((r) => r.data) });

  const stats = statsData;
  const dailyPnl = dailyPnlData?.items ?? [];
  const stockStats = [...(stockStatsData?.items ?? [])].sort(
    (a, b) => new Date(b.lastSellAt ?? 0).getTime() - new Date(a.lastSellAt ?? 0).getTime(),
  );
  const totalPages = Math.ceil(stockStats.length / perPage);
  const currentPage = totalPages > 0 ? Math.min(page, totalPages) : 1;
  const pageItems = stockStats.slice((currentPage - 1) * perPage, currentPage * perPage);
  const netAsset = balanceData?.netAsset ?? 0;

  useEffect(() => {
    handleGoToPage(1);
  }, [strategyTypeParam, dateRange.from, dateRange.to, handleGoToPage]);

  const balanceHistory = useMemo(() => {
    if (!dailyPnl.length || !netAsset) return [];
    let cumulative = netAsset - dailyPnl.reduce((sum, d) => sum + d.profit, 0);
    return dailyPnl.map((d) => { cumulative += d.profit; return { date: d.date, balance: cumulative }; });
  }, [dailyPnl, netAsset]);

  const totalTrades = stats?.totalTrades ?? 0;
  const winRate = stats?.winRate ?? 0;
  const totalProfit = stats?.totalProfit ?? 0;
  const totalProfitRate = stats?.totalProfitRate ?? 0;
  const winRateColor = winRate >= 50 ? "c-up" : "c-down";
  const profitColor = getPnlClass(totalProfit, "text-text-1");

  return (
    <div className="space-y-4">
      <Card title="전략 필터">
        <StrategyFilterChips
          strategies={strategies}
          excluded={excluded}
          onToggle={toggle}
          onResetAll={resetAll}
        />
      </Card>

      <Card title="성과 요약">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-surface-2"><BarChart3 className="w-4 h-4 text-text-3" /></div>
            <div><p className="text-xs text-text-3 mb-1">거래</p><p className="text-lg font-bold num">{totalTrades}<span className="text-sm font-normal text-text-3 ml-1">건</span></p></div>
          </div>
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-surface-2"><Target className="w-4 h-4 text-text-3" /></div>
            <div><p className="text-xs text-text-3 mb-1">승률</p><p className={`text-lg font-bold num ${winRateColor}`}>{winRate.toFixed(1)}%</p></div>
          </div>
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-surface-2"><TrendingUp className="w-4 h-4 text-text-3" /></div>
            <div><p className="text-xs text-text-3 mb-1">손익</p><p className={`text-lg font-bold num ${profitColor}`}>{formatSignedKrwWithRate(totalProfit, totalProfitRate)}</p></div>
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

      <Card title="종목별 손익">
        {stockStats.length === 0 ? <EmptyState message="데이터 없음" /> : (
          <>
          <div className="space-y-2 md:hidden">
            {pageItems.map((stock: StockStats) => {
              const profitClass = getPnlClass(stock.totalProfit, "text-text-2");
              return (
                <Link key={`${stock.stockCode}-${stock.strategyType ?? ""}`} to={`/stocks/${stock.stockCode}`} className="block rounded-lg bg-bg px-3 py-2.5 hover:bg-surface-2 transition-colors">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div>
                        <span className="font-medium">{stock.stockName}</span>
                        <span className="text-text-3 text-xs ml-1.5 num">{stock.stockCode}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 mt-1">
                        {(stock.strategyType ? [stock.strategyType] : []).map((strategyType) => (
                          <span key={strategyType} className={`text-[10px] font-medium ${getStrategyColor(strategyType)}`}>{getStrategyLabel(strategyType)}</span>
                        ))}
                        <span className="text-[10px] text-text-3 num">{stock.totalTrades}건</span>
                        <Badge variant={stock.winRate >= 50 ? "success" : "danger"}>{stock.winRate.toFixed(1)}%</Badge>
                      </div>
                    </div>
                    <div className="text-right num font-medium shrink-0">
                      <span className={profitClass}>{formatSignedKrwWithRate(stock.totalProfit, stock.profitRate)}</span>
                    </div>
                  </div>
                  <div className="text-[11px] text-text-3 num mt-2">
                    {formatKrw(stock.avgBuyPrice)} → {formatKrw(stock.avgSellPrice)} · {stock.winCount}/{stock.lossCount}
                  </div>
                </Link>
              );
            })}
          </div>
          <div className="hidden md:block overflow-x-auto">
            <table className="ui-table w-full">
              <thead><tr>
                <th>종목</th><th className="text-center">전략</th><th className="text-right">거래</th>
                <th className="text-right hidden sm:table-cell">매수 평균</th><th className="text-right hidden sm:table-cell">매도 평균</th>
                <th className="text-right">승률</th><th className="text-right">손익</th>
                <th className="text-center min-w-[100px] hidden md:table-cell">승/패</th>
              </tr></thead>
              <tbody>
                {pageItems.map((stock: StockStats) => {
                  const sc = stock.winCount + stock.lossCount;
                  const wr = sc > 0 ? (stock.winCount / sc) * 100 : 0;
                  const profitClass = getPnlClass(stock.totalProfit, "text-text-2");
                  return (
                    <tr key={`${stock.stockCode}-${stock.strategyType ?? ""}`}>
                      <td><Link to={`/stocks/${stock.stockCode}`} className="hover:text-brand transition-colors"><span className="font-medium">{stock.stockName}</span><span className="text-text-3 text-xs ml-1.5 num">{stock.stockCode}</span></Link></td>
                      <td className="text-center">
                        <div className="flex flex-wrap justify-center gap-1">
                          {(stock.strategyType ? [stock.strategyType] : []).map((strategyType) => (
                            <span key={strategyType} className={`text-[10px] font-medium ${getStrategyColor(strategyType)}`}>{getStrategyLabel(strategyType)}</span>
                          ))}
                        </div>
                      </td>
                      <td className="text-right num text-text-2">{stock.totalTrades}<span className="text-[10px] text-text-3 ml-0.5">건</span></td>
                      <td className="text-right num text-text-2 hidden sm:table-cell">{formatKrw(stock.avgBuyPrice)}</td>
                      <td className="text-right num text-text-2 hidden sm:table-cell">{formatKrw(stock.avgSellPrice)}</td>
                      <td className="text-right"><div className="flex justify-end"><Badge variant={stock.winRate >= 50 ? "success" : "danger"}>{stock.winRate.toFixed(1)}%</Badge></div></td>
                      <td className="text-right num font-medium"><span className={profitClass}>{formatSignedKrwWithRate(stock.totalProfit, stock.profitRate)}</span></td>
                      <td className="text-center hidden md:table-cell">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-2 bg-surface-2 rounded-full overflow-hidden"><div className="h-full rounded-full" style={{ width: `${wr}%`, backgroundColor: wr >= 50 ? COLOR_UP : COLOR_DOWN }} /></div>
                          <span className="text-[10px] text-text-3 w-8 text-right num">{stock.winCount}/{stock.lossCount}</span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <PaginationControls
            current={currentPage}
            total={totalPages}
            totalCount={stockStats.length}
            onPrev={handlePrevPage}
            onNext={handleNextPage}
          />
          </>
        )}
      </Card>
    </div>
  );
}
