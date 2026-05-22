import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { portfolioApi } from "@/entities/portfolio";
import { type Execution } from "@/entities/portfolio/model/types";
import { tradeApi } from "@/entities/trade";
import { type Trade } from "@/entities/trade/model/types";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyChip } from "@/shared/ui/StrategyChip";
import { PnlText } from "@/shared/ui/PnlText";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";

const PAGE_SIZE = 10;

interface Row {
  key: string;
  time: string;
  stockCode: string;
  stockName: string;
  side: "buy" | "sell";
  quantity: number;
  price: number;
  totalAmount: number;
  strategyType: string | null;
  tradeReason: string | null;
  realizedProfit: number | null;
  realizedProfitRate: number | null;
}

function mergeRows(kis: Execution[] | undefined, db: Trade[] | undefined): Row[] {
  const rows: Row[] = [];

  for (const e of kis ?? []) {
    rows.push({
      key: `k:${e.orderNo}`,
      time: e.executedAt,
      stockCode: e.stockCode,
      stockName: e.stockName,
      side: e.side === "buy" ? "buy" : "sell",
      quantity: e.quantity,
      price: e.price,
      totalAmount: e.totalAmount,
      strategyType: e.strategyType,
      tradeReason: e.tradeReason,
      realizedProfit: e.realizedProfit,
      realizedProfitRate: e.realizedProfitRate,
    });
  }

  const kisOrderNoSet = new Set(
    (kis ?? []).map((e) => e.orderNo).filter(Boolean),
  );
  const FILLED_STATUSES = new Set(["filled", "simulated", "unconfirmed"]);

  for (const t of db ?? []) {
    if (!FILLED_STATUSES.has(t.status)) continue;
    if (t.kisOrderNo && kisOrderNoSet.has(t.kisOrderNo)) continue;
    rows.push({
      key: `d:${t.id}`,
      time: t.executedAt ?? t.createdAt,
      stockCode: t.stockCode,
      stockName: t.stockName,
      side: t.side,
      quantity: t.quantity,
      price: t.price,
      totalAmount: t.totalAmount,
      strategyType: t.strategyType,
      tradeReason: t.tradeReason,
      realizedProfit: t.realizedProfit,
      realizedProfitRate: t.realizedProfitRate,
    });
  }

  return rows.sort((a, b) => dayjs(b.time).valueOf() - dayjs(a.time).valueOf());
}

export function ExecutionTimeline() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const today = dayjs().format("YYYY-MM-DD");

  const { data: kis, isLoading: l1 } = useQuery({
    queryKey: ["kisExecutions"],
    queryFn: () => portfolioApi.getExecutions().then((r) => r.data),
    refetchInterval: 15_000,
  });

  const dbQuery = useQuery({
    queryKey: ["tradesToday", today],
    queryFn: () =>
      tradeApi.getList({ from: today, to: today, page: 1, perPage: 100 }).then((r) => r.data),
    refetchInterval: 15_000,
  });

  const dbItems = dbQuery.data?.items ?? [];
  const rows = mergeRows(kis as Execution[] | undefined, dbItems as Trade[]);

  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageRows = rows.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  return (
    <section className="ui-card">
      <header className="flex items-center justify-between px-5 pt-4.5 pb-3">
        <h2 className="text-[14px] font-bold text-text">체결 내역</h2>
        <span className="text-[11px] text-text-3">오늘 · {rows.length}건</span>
      </header>
      {l1 || dbQuery.isLoading ? (
        <div className="p-6 flex justify-center">
          <Spinner />
        </div>
      ) : !rows.length ? (
        <EmptyState message="오늘 체결 내역이 없습니다" />
      ) : (
        <>
          <ol>
            {pageRows.map((r) => {
              const time = dayjs(r.time).format("HH:mm:ss");
              const isBuy = r.side === "buy";
              const badgeColor = isBuy ? "var(--color-up)" : "var(--color-down)";
              const badgeBg = isBuy ? "rgba(208,50,56,.12)" : "rgba(56,200,255,.14)";
              const sideLabel = isBuy ? "매수" : "매도";
              // 종목명 길이에 따라 폰트 사이즈 단계 조정 — 영역 초과 방지
              const nameLen = r.stockName.length;
              const nameClass = nameLen > 15 ? "text-[11px]" : nameLen > 10 ? "text-[12px]" : "text-[14px]";
              return (
                <li
                  key={r.key}
                  onClick={() => navigate(`/stocks/${r.stockCode}`)}
                  className="px-5 py-3 border-t border-line cursor-pointer hover:bg-chip"
                >
                  {/* 모바일: stack */}
                  <div className="md:hidden">
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-[12px] text-text-3 num">{time}</span>
                        <span
                          className="text-[11px] font-bold px-1.5 py-0.5 rounded"
                          style={{ color: badgeColor, backgroundColor: badgeBg }}
                        >
                          {sideLabel}
                        </span>
                      </div>
                      <div className="flex flex-col items-end shrink-0">
                        <span className="text-[10px] text-text-3 num">
                          {formatQuantity(r.quantity)} × {formatKrw(r.price)}
                        </span>
                        <span className="text-[13px] font-bold num">{formatKrw(r.totalAmount)}</span>
                        {r.side === "sell" && r.realizedProfit != null && (
                          <PnlText profit={r.realizedProfit} rate={r.realizedProfitRate} className="text-[10px] mt-0.5" />
                        )}
                      </div>
                    </div>
                    <div className="min-w-0 mt-1">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className={`font-bold text-text truncate min-w-0 ${nameClass}`}>{r.stockName}</span>
                        <span className="text-[11px] text-text-3 num shrink-0">{r.stockCode}</span>
                        {r.strategyType && (
                          <div className="shrink-0"><StrategyChip strategyType={r.strategyType} /></div>
                        )}
                      </div>
                      {r.tradeReason && (
                        <p className="text-[11px] text-text-3 mt-0.5 truncate">{r.tradeReason}</p>
                      )}
                    </div>
                  </div>
                  {/* 데스크탑: grid */}
                  <div className="hidden md:grid grid-cols-[110px_1fr_auto] gap-4.5 items-center">
                    <div className="flex items-center gap-2">
                      <span className="text-[12px] text-text-3 num">{time}</span>
                      <span
                        className="text-[11px] font-bold px-1.5 py-0.5 rounded"
                        style={{ color: badgeColor, backgroundColor: badgeBg }}
                      >
                        {sideLabel}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className={`font-bold text-text truncate min-w-0 ${nameClass}`}>{r.stockName}</span>
                        <span className="text-[11px] text-text-3 num shrink-0">{r.stockCode}</span>
                        {r.strategyType && (
                          <div className="shrink-0"><StrategyChip strategyType={r.strategyType} /></div>
                        )}
                      </div>
                      {r.tradeReason && (
                        <p className="text-[11px] text-text-3 mt-0.5 truncate">{r.tradeReason}</p>
                      )}
                    </div>
                    <div className="text-right">
                      <p className="text-[11px] text-text-3 num">
                        {formatQuantity(r.quantity)} × {formatKrw(r.price)}
                      </p>
                      <p className="text-[14px] font-bold num">{formatKrw(r.totalAmount)}</p>
                      {r.side === "sell" && r.realizedProfit != null && (
                        <PnlText profit={r.realizedProfit} rate={r.realizedProfitRate} className="text-[11px]" />
                      )}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
          {totalPages > 1 && (
            <div className="flex items-center justify-center gap-4 text-xs text-text-3 px-5 py-3 border-t border-line">
              <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1} className="px-2 py-1 hover:text-text transition-colors disabled:opacity-30">이전</button>
              <span className="num text-text-2">{safePage} / {totalPages}</span>
              <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages} className="px-2 py-1 hover:text-text transition-colors disabled:opacity-30">다음</button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
