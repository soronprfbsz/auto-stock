import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
  ReferenceLine,
} from "recharts";
import { BarChart3, Target, TrendingUp, Brain } from "lucide-react";
import { tradeApi } from "@/entities/trade/api";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { formatKrw } from "@/shared/lib/format-number";
import type { DailyPnl, StockStats } from "@/entities/trade/model";

const COLOR_UP = "#EF4444"; // 한국 관행: 상승=빨강
const COLOR_DOWN = "#3B82F6"; // 한국 관행: 하락=파랑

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

  const stats = statsData;
  const dailyPnl = dailyPnlData?.items ?? [];
  const stockStats = [...(stockStatsData?.items ?? [])].sort(
    (a, b) => b.totalProfit - a.totalProfit
  );

  const totalTrades = stats?.totalTrades ?? 0;
  const winRate = stats?.winRate ?? 0;
  const totalProfit = stats?.totalProfit ?? 0;
  const aiAccuracy = stats?.aiAccuracy ?? 0;

  const winRateColor = winRate >= 50 ? "c-up" : "c-down";
  const profitColor =
    totalProfit > 0 ? "c-up" : totalProfit < 0 ? "c-down" : "text-tx-1";

  return (
    <div className="space-y-6 animate-in">
      {/* Header */}
      <div>
        <h2 className="text-lg font-bold">매매 통계</h2>
        <p className="text-xs text-tx-3 mt-1">AI 자동매매 성과 분석</p>
      </div>

      {/* 성과 요약 4카드 */}
      <Card title="성과 요약">
        <div className="grid grid-cols-2 xl:grid-cols-4 gap-4">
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
              <p className="text-[11px] text-tx-3 mt-0.5 opacity-60 num">주문 {stats?.totalOrders ?? 0}건</p>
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

          <div className="flex items-start gap-3">
            <div className="p-2 rounded-lg bg-gold/10">
              <Brain className="w-4 h-4 text-gold" />
            </div>
            <div>
              <p className="text-xs text-tx-3 mb-1">AI 적중률</p>
              <p className="text-lg font-bold num text-gold">
                {aiAccuracy.toFixed(1)}%
              </p>
            </div>
          </div>
        </div>
      </Card>

      {/* 일별 손익 차트 */}
      <Card title="일별 손익 (최근 30일)">
        {dailyPnl.length === 0 ? (
          <EmptyState message="일별 손익 데이터가 없습니다" />
        ) : (
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={dailyPnl}>
              <CartesianGrid strokeDasharray="3 3" stroke="#2A2A2A" vertical={false} />
              <XAxis
                dataKey="date"
                tickFormatter={(v: string) => {
                  const parts = v.split("-");
                  return `${parts[1]}/${parts[2]}`;
                }}
                tick={{ fill: "#888", fontSize: 11 }}
                axisLine={{ stroke: "#2A2A2A" }}
                tickLine={false}
              />
              <YAxis
                domain={[
                  (min: number) => Math.min(min, 0),
                  (max: number) => Math.max(max, 0),
                ]}
                tickFormatter={(v: number) =>
                  v === 0 ? "0" : new Intl.NumberFormat("ko-KR").format(v)
                }
                tick={{ fill: "#888", fontSize: 11 }}
                axisLine={{ stroke: "#2A2A2A" }}
                tickLine={false}
                width={80}
              />
              <ReferenceLine y={0} stroke="#555" strokeDasharray="3 3" />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#1E1E1E",
                  border: "1px solid #333",
                  borderRadius: 8,
                  fontSize: 12,
                }}
                labelStyle={{ color: "#aaa" }}
                formatter={(value) => [formatKrw(Number(value)), "손익"]}
                labelFormatter={(label) => String(label)}
              />
              <Bar dataKey="profit" radius={[4, 4, 0, 0]}>
                {dailyPnl.map((entry: DailyPnl, index: number) => (
                  <Cell
                    key={index}
                    fill={entry.profit >= 0 ? COLOR_UP : COLOR_DOWN}
                    fillOpacity={0.85}
                  />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </Card>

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
                  <th className="min-w-[100px] hidden md:table-cell">승/패</th>
                </tr>
              </thead>
              <tbody>
                {stockStats.map((stock: StockStats) => {
                  const profitPositive = stock.totalProfit >= 0;
                  const sellCount = stock.winCount + stock.lossCount;
                  const winRatio = sellCount > 0
                    ? (stock.winCount / sellCount) * 100
                    : 0;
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
                      <td className="hidden md:table-cell">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-2 bg-elevated rounded-full overflow-hidden">
                            <div
                              className="h-full rounded-full"
                              style={{
                                width: `${winRatio}%`,
                                backgroundColor: winRatio >= 50 ? COLOR_UP : COLOR_DOWN,
                              }}
                            />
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
