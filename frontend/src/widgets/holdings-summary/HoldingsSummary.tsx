import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { portfolioApi } from "@/entities/portfolio/api";
import type { BalanceItem } from "@/entities/portfolio/model";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";

function HoldingRow({ item }: { item: BalanceItem }) {
  const rateClass = getPnlClass(item.profitRate, "text-tx-3");

  return (
    <Link
      to={`/stocks/${item.stockCode}`}
      className="flex items-center justify-between py-2 hover:bg-elevated/50 transition-colors rounded"
    >
      <div className="min-w-0">
        <span className="text-[13px] font-medium text-tx">{item.stockName}</span>
        <div className="text-[11px] text-tx-3 num mt-0.5">
          {formatKrw(item.averagePrice)} · {item.quantity}주 · {formatKrw(item.averagePrice * item.quantity)}
        </div>
      </div>
      <div className="text-right shrink-0 ml-4">
        <div className={`text-[13px] font-semibold num ${rateClass}`}>
          {formatPercent(item.profitRate)}
        </div>
      </div>
    </Link>
  );
}

function StrategySection({ strategyType, items }: { strategyType: string | null; items: BalanceItem[] }) {
  const label = strategyType ? getStrategyLabel(strategyType) : "미분류";
  const colorClass = getStrategyColor(strategyType);

  return (
    <div>
      <div className="flex items-center gap-2 pt-2 pb-1">
        <span className={`text-[11px] font-semibold tracking-wide ${colorClass}`}>{label}</span>
        <div className="flex-1 border-t border-border" />
      </div>
      <div className="divide-y divide-border">
        {items.map((item) => (
          <HoldingRow key={`${item.stockCode}-${item.strategyType ?? "null"}`} item={item} />
        ))}
      </div>
    </div>
  );
}

export function HoldingsSummary() {
  const { data } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const items = data?.items ?? [];

  // 전략별 그룹핑
  const groupMap = new Map<string | null, BalanceItem[]>();
  for (const item of items) {
    const key = item.strategyType || null;
    const group = groupMap.get(key);
    if (group) group.push(item);
    else groupMap.set(key, [item]);
  }

  // 전략명 알파벳순 정렬, 미분류(null)는 맨 뒤
  const sortedKeys = [...groupMap.keys()].sort((a, b) => {
    if (a === null) return 1;
    if (b === null) return -1;
    return getStrategyLabel(a).localeCompare(getStrategyLabel(b), "ko");
  });

  return (
    <Card title="보유 종목" className="h-full [&>div:last-child]:pt-0 [&>div:last-child]:px-4 [&>div:last-child]:md:px-5 [&>div:last-child]:pb-3">
      {!items.length ? (
        <EmptyState icon="💼" message="보유 종목 없음" description="매수가 체결되면 표시됩니다" className="py-4" />
      ) : (
        <>
          <div className="space-y-1">
            {sortedKeys.map((key) => (
              <StrategySection
                key={key ?? "__null__"}
                strategyType={key}
                items={groupMap.get(key)!}
              />
            ))}
          </div>
          <div className="flex items-center text-xs text-tx-3 pt-2 mt-1 border-t border-border">
            <span>총 <span className="num text-tx-2">{items.length}</span>종목</span>
          </div>
        </>
      )}
    </Card>
  );
}

export default HoldingsSummary;
