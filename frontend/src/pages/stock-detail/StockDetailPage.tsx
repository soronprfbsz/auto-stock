import { useParams, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { PriceHeader } from "@/widgets/price-header/PriceHeader";
import { PriceLineChart } from "@/widgets/price-chart/PriceLineChart";
import { stockApi } from "@/entities/stock/api";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="ui-card p-4">
      <p className="text-xs text-tx-3 mb-1">{label}</p>
      <p className="num text-sm font-semibold text-tx">{value}</p>
    </div>
  );
}

export function Component() {
  const { stockCode } = useParams<{ stockCode: string }>();
  const navigate = useNavigate();

  // 종목 목록에서 종목명 가져오기
  const { data: stockList } = useQuery({
    queryKey: ["stocks"],
    queryFn: () => stockApi.getList().then((r) => r.data),
  });

  const { data: priceData, isLoading } = useQuery({
    queryKey: ["stockPrice", stockCode],
    queryFn: () => stockApi.getPrice(stockCode!).then((r) => r.data),
    enabled: !!stockCode,
    refetchInterval: 30_000,
  });

  if (!stockCode) {
    return <EmptyState message="종목코드가 없습니다" />;
  }

  const stockInfo = stockList?.items?.find((s) => s.stockCode === stockCode);
  const stockName = priceData?.stockName || stockInfo?.stockName || "";

  return (
    <div className="space-y-4 md:space-y-5">
      {/* header */}
      <div className="animate-in flex items-center gap-3">
        <button
          onClick={() => navigate(-1)}
          className="p-1.5 rounded-lg hover:bg-elevated transition-colors text-tx-3 hover:text-tx"
        >
          <ArrowLeft size={18} />
        </button>
        <div>
          <h1 className="text-lg md:text-xl font-bold flex items-center gap-2">
            {stockName || stockCode}
            {stockName && (
              <span className="text-sm font-normal text-tx-3 num">{stockCode}</span>
            )}
          </h1>
          {!stockName && (
            <p className="text-xs md:text-sm text-tx-3 mt-0.5 num">{stockCode}</p>
          )}
        </div>
      </div>

      {/* real-time price */}
      <PriceHeader stockCode={stockCode} />

      {/* chart */}
      <PriceLineChart stockCode={stockCode} />

      {/* stat cards */}
      {isLoading ? (
        <Spinner size="sm" />
      ) : priceData ? (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 animate-in delay-3">
          <StatCard label="시가" value={formatKrw(priceData.openPrice)} />
          <StatCard label="고가" value={formatKrw(priceData.highPrice)} />
          <StatCard label="저가" value={formatKrw(priceData.lowPrice)} />
          <StatCard label="거래량" value={formatQuantity(priceData.volume)} />
        </div>
      ) : null}
    </div>
  );
}
