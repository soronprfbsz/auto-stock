import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw } from "@/shared/lib/format-number";

export function PerformanceSummary() {
  const { data } = useQuery({
    queryKey: ["portfolio", "today-trades"],
    queryFn: () => portfolioApi.getTodayTrades().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const buyCount = data?.buyCount ?? 0;
  const sellCount = data?.sellCount ?? 0;
  const buyAmount = data?.buyAmount ?? 0;
  const sellAmount = data?.sellAmount ?? 0;
  const totalCount = data?.totalCount ?? 0;

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 md:gap-3">
      <StatCard label="당일 거래" value={`${totalCount}`} unit="건" note={`매수 ${buyCount} · 매도 ${sellCount}`} />
      <StatCard label="당일 매수금" value={formatKrw(buyAmount)} mono />
      <StatCard label="당일 매도금" value={formatKrw(sellAmount)} mono />
      <StatCard
        label="당일 순매수"
        value={formatKrw(buyAmount - sellAmount)}
        mono
        colorClass={buyAmount - sellAmount > 0 ? "c-up" : buyAmount - sellAmount < 0 ? "c-down" : ""}
      />
    </div>
  );
}

function StatCard({
  label,
  value,
  note,
  unit,
  mono,
  colorClass,
}: {
  label: string;
  value: string;
  note?: string;
  unit?: string;
  mono?: boolean;
  colorClass?: string;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p className={`text-lg font-bold ${mono ? "num" : ""} ${colorClass ?? ""}`}>
        {value}
        {unit && <span className="text-sm font-normal text-tx-3 ml-1">{unit}</span>}
      </p>
      {note && <p className="text-[11px] text-tx-3 mt-0.5 opacity-60">{note}</p>}
    </div>
  );
}

export default PerformanceSummary;
