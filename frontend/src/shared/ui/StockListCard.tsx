/**
 * 종목 목록 카드 — 종목별 성과 / 보유 종목 공통 컴포넌트
 */

import { useState } from "react";
import { Link } from "react-router-dom";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Spinner } from "@/shared/ui/Spinner";
import { formatPercent } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";

const PER_PAGE = 5;

const CHIP_BG: Record<string, string> = {
  "text-blue-400": "bg-blue-500/10",
  "text-purple-400": "bg-purple-500/10",
  "text-orange-400": "bg-orange-500/10",
  "text-emerald-400": "bg-emerald-500/10",
  "text-red-400": "bg-red-500/10",
  "text-cyan-400": "bg-cyan-500/10",
  "text-amber-400": "bg-amber-500/10",
  "text-fuchsia-400": "bg-fuchsia-500/10",
};

export interface StockListItem {
  stockCode: string;
  stockName: string;
  strategies: string[];
  /** 우측 상단: 수익률 % */
  rate: number;
  /** 우측 하단: 보조 텍스트 (예: "+₩1,000 · 3건" 또는 "₩339,900") */
  subText: string;
}

function StockRow({ item }: { item: StockListItem }) {
  const rateClass = getPnlClass(item.rate, "text-text-3");

  return (
    <Link
      to={`/stocks/${item.stockCode}`}
      className="flex items-center justify-between py-2 hover:bg-surface-2/50 transition-colors rounded"
    >
      <div className="min-w-0">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-[13px] font-medium text-text">{item.stockName}</span>
          {item.strategies.map((st) => {
            const sc = getStrategyColor(st);
            const bg = CHIP_BG[sc] ?? "bg-text-3/10";
            return (
              <span key={st} className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium ${sc} ${bg}`}>
                {getStrategyLabel(st)}
              </span>
            );
          })}
        </div>
        <div className="text-[11px] text-text-3 num mt-0.5">{item.stockCode}</div>
      </div>
      <div className="text-right shrink-0 ml-4">
        <div className={`text-[13px] font-semibold num ${rateClass}`}>
          {formatPercent(item.rate)}
        </div>
        <div className="text-[11px] text-text-3 num mt-0.5">{item.subText}</div>
      </div>
    </Link>
  );
}

export function StockListCard({ title, items, isLoading, emptyIcon, emptyMessage, emptyDesc }: {
  title: string;
  items: StockListItem[];
  isLoading?: boolean;
  emptyIcon?: string;
  emptyMessage?: string;
  emptyDesc?: string;
}) {
  const [page, setPage] = useState(1);
  const totalPages = Math.ceil(items.length / PER_PAGE);
  const pageItems = items.slice((page - 1) * PER_PAGE, page * PER_PAGE);

  return (
    <Card title={title} className="h-full [&>div:last-child]:pt-0 [&>div:last-child]:px-4 [&>div:last-child]:md:px-5 [&>div:last-child]:pb-3">
      {isLoading ? (
        <Spinner />
      ) : !items.length ? (
        <EmptyState icon={emptyIcon ?? "📊"} message={emptyMessage ?? "데이터 없음"} description={emptyDesc} className="py-4" />
      ) : (
        <>
          <div className="divide-y divide-border">
            {pageItems.map((item, i) => <StockRow key={`${item.stockCode}-${item.strategies[0] ?? i}`} item={item} />)}
          </div>
          <div className="flex items-center justify-between text-xs text-text-3 pt-2 mt-1 border-t border-line">
            <span>총 <span className="num text-text-2">{items.length}</span>종목</span>
            {totalPages > 1 && (
              <div className="flex items-center gap-3">
                <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="text-text-3 hover:text-text transition-colors disabled:opacity-30 px-1">이전</button>
                <span className="num text-text-2">{page} / {totalPages}</span>
                <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="text-text-3 hover:text-text transition-colors disabled:opacity-30 px-1">다음</button>
              </div>
            )}
          </div>
        </>
      )}
    </Card>
  );
}
