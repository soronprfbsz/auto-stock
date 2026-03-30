import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw } from "@/shared/lib/format-number";

export function HoldingsSummary() {
  const { data } = useQuery({
    queryKey: ["holdings"],
    queryFn: () => portfolioApi.getHoldings().then((r) => r.data),
    refetchInterval: 30_000,
  });

  return (
    <Card title="보유 종목" className="h-full">
      {!data?.items?.length ? (
        <EmptyState icon="💼" message="보유 종목 없음" description="매수가 체결되면 표시됩니다" className="py-6" />
      ) : (
        <div className="space-y-1.5">
          {data.items.slice(0, 5).map((h) => (
            <Link key={h.id} to={`/stocks/${h.stockCode}`} className="flex items-center justify-between py-1.5 px-3 rounded-lg bg-bg text-[13px] hover:bg-elevated transition-colors">
              <div>
                <span className="font-medium">{h.stockName}</span>
                <span className="text-tx-3 text-xs ml-1.5 num">{h.stockCode}</span>
              </div>
              <div className="flex gap-3 num text-xs">
                <span className="text-tx-2">{h.quantity}주</span>
                <span className="text-tx-3">{formatKrw(h.averageBuyPrice)}</span>
              </div>
            </Link>
          ))}
          {(data?.items?.length ?? 0) > 5 && (
            <p className="text-xs text-tx-3 text-center pt-1">외 {data!.items.length - 5}종목</p>
          )}
        </div>
      )}
    </Card>
  );
}

export default HoldingsSummary;
