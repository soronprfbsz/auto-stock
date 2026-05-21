import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

function Tile({
  label,
  value,
  sub,
  emphasised,
}: {
  label: string;
  value: string;
  sub?: string;
  emphasised?: boolean;
}) {
  if (emphasised) {
    return (
      <div
        className="rounded-[var(--r-card)] p-4.5"
        style={{ background: "var(--color-brand)", color: "var(--color-brand-ink)" }}
      >
        <p
          className="text-[11px] font-semibold uppercase tracking-[0.04em]"
          style={{ color: "color-mix(in oklab, var(--color-brand-ink) 60%, transparent)" }}
        >
          {label}
        </p>
        <p
          className="font-display num mt-1"
          style={{ fontSize: 20, fontWeight: 800, letterSpacing: "-0.015em" }}
        >
          {value}
        </p>
        {sub && (
          <p
            className="text-[11px] mt-0.5"
            style={{ color: "color-mix(in oklab, var(--color-brand-ink) 70%, transparent)" }}
          >
            {sub}
          </p>
        )}
      </div>
    );
  }
  return (
    <div className="rounded-[var(--r-card)] bg-surface-2 p-4.5">
      <p className="text-[11px] font-semibold uppercase tracking-[0.04em] text-text-3">{label}</p>
      <p
        className="font-display num mt-1 text-text"
        style={{ fontSize: 20, fontWeight: 800, letterSpacing: "-0.015em" }}
      >
        {value}
      </p>
      {sub && <p className="text-[11px] text-text-3 mt-0.5">{sub}</p>}
    </div>
  );
}

export function TodayBento() {
  const { data, isLoading } = useQuery({
    queryKey: ["todayTrades"],
    queryFn: () => portfolioApi.getTodayTrades().then((r) => r.data),
    refetchInterval: 30_000,
  });
  const { data: balance } = useQuery({
    queryKey: ["balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  if (isLoading || !data) {
    return (
      <div className="ui-card flex items-center justify-center" style={{ minHeight: 220 }}>
        <Spinner />
      </div>
    );
  }

  const sign = data.realizedProfit >= 0 ? "+" : "";

  return (
    <div className="grid grid-cols-2 gap-2.5">
      <Tile
        label="오늘 손익"
        value={`${sign}${formatKrw(data.realizedProfit)}`}
        sub={`${sign}${formatPercent(data.realizedProfitRate)}`}
        emphasised
      />
      <Tile
        label="거래 건수"
        value={`${data.totalCount}건`}
        sub={`매수 ${data.buyCount} · 매도 ${data.sellCount}`}
      />
      <Tile label="보유종목 평가액" value={formatKrw(balance?.stockEvalAmount ?? 0)} />
      <Tile
        label="총 자산"
        value={formatKrw(balance?.totalEvalAmount ?? 0)}
        sub={
          balance
            ? `${balance.totalProfitLoss >= 0 ? "+" : ""}${formatKrw(balance.totalProfitLoss)} · ${
                balance.totalProfitRate >= 0 ? "+" : ""
              }${formatPercent(balance.totalProfitRate)}`
            : undefined
        }
      />
    </div>
  );
}
