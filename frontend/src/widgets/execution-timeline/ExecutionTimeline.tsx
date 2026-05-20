import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useInfiniteScroll } from "@/shared/lib/useInfiniteScroll";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { portfolioApi } from "@/entities/portfolio";
import { type Execution } from "@/entities/portfolio/model/types";
import { tradeApi } from "@/entities/trade";
import { type Trade } from "@/entities/trade/model/types";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyChip } from "@/shared/ui/StrategyChip";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";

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
    });
  }

  return rows.sort((a, b) => dayjs(b.time).valueOf() - dayjs(a.time).valueOf());
}

export function ExecutionTimeline() {
  const navigate = useNavigate();
  const today = dayjs().format("YYYY-MM-DD");

  const { data: kis, isLoading: l1 } = useQuery({
    queryKey: ["kisExecutions"],
    queryFn: () => portfolioApi.getExecutions().then((r) => r.data),
    refetchInterval: 15_000,
  });

  const dbQuery = useInfiniteQuery({
    queryKey: ["tradesToday", today],
    queryFn: ({ pageParam = 1 }) =>
      tradeApi.getList({ from: today, to: today, page: pageParam, perPage: 10 }).then((r) => r.data),
    getNextPageParam: (last) =>
      last.pagination.page < last.pagination.totalPages ? last.pagination.page + 1 : undefined,
    initialPageParam: 1,
    refetchInterval: 15_000,
  });

  const dbItems = (dbQuery.data?.pages ?? []).flatMap((p) => p.items ?? []);
  const rows = mergeRows(kis as Execution[] | undefined, dbItems as Trade[]);

  const sentinelRef = useInfiniteScroll<HTMLLIElement>({
    enabled: !!dbQuery.hasNextPage && !dbQuery.isFetchingNextPage,
    onIntersect: () => dbQuery.fetchNextPage(),
  });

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
        <ol>
          {rows.map((r) => (
            <li
              key={r.key}
              onClick={() => navigate(`/stocks/${r.stockCode}`)}
              className="grid grid-cols-[110px_1fr_auto] gap-4.5 px-5 py-3 border-t border-line cursor-pointer hover:bg-chip"
            >
              <div className="flex items-center gap-2">
                <span className="text-[12px] text-text-3 num">
                  {dayjs(r.time).format("HH:mm:ss")}
                </span>
                <span
                  className="text-[11px] font-bold px-1.5 py-0.5 rounded"
                  style={{
                    color: r.side === "buy" ? "var(--color-up)" : "var(--color-down)",
                    backgroundColor:
                      r.side === "buy" ? "rgba(208,50,56,.12)" : "rgba(56,200,255,.14)",
                  }}
                >
                  {r.side === "buy" ? "매수" : "매도"}
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-bold text-text">{r.stockName}</span>
                  <span className="text-[11px] text-text-3 num">{r.stockCode}</span>
                  {r.strategyType && <StrategyChip strategyType={r.strategyType} />}
                </div>
                {r.tradeReason && (
                  <p className="text-[11px] text-text-3 mt-0.5">{r.tradeReason}</p>
                )}
              </div>
              <div className="text-right">
                <p className="text-[11px] text-text-3 num">
                  {formatQuantity(r.quantity)} × {formatKrw(r.price)}
                </p>
                <p className="text-[14px] font-bold num">{formatKrw(r.totalAmount)}</p>
              </div>
            </li>
          ))}
          {dbQuery.hasNextPage && <li ref={sentinelRef} className="h-1" aria-hidden />}
          {dbQuery.isFetchingNextPage && (
            <li className="p-4 flex justify-center"><Spinner /></li>
          )}
        </ol>
      )}
    </section>
  );
}
