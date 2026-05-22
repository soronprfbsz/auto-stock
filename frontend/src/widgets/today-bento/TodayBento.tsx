import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

type TileTone = "default" | "brand" | "pnl-up" | "pnl-down";

const TONE_STYLES: Record<Exclude<TileTone, "default">, { bg: string; ink: string }> = {
  brand: { bg: "var(--color-brand)", ink: "var(--color-brand-ink)" },
  // 한국식 컨벤션: 이익=빨강(color-up), 손실=하늘색(color-down)
  "pnl-up": { bg: "var(--color-up)", ink: "#ffffff" },
  "pnl-down": { bg: "var(--color-down)", ink: "var(--color-brand-ink)" },
};

function Tile({
  label,
  value,
  sub,
  tone = "default",
  large = false,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: TileTone;
  large?: boolean;
}) {
  const valueSize = large ? 28 : 20;
  const subClass = large ? "text-[14px] font-semibold" : "text-[11px]";
  if (tone !== "default") {
    const { bg, ink } = TONE_STYLES[tone];
    return (
      <div className="rounded-[var(--r-card)] p-4.5" style={{ background: bg, color: ink }}>
        <p
          className="text-[11px] font-semibold uppercase tracking-[0.04em]"
          style={{ color: `color-mix(in oklab, ${ink} 60%, transparent)` }}
        >
          {label}
        </p>
        <p
          className="font-display num mt-1"
          style={{ fontSize: valueSize, fontWeight: 800, letterSpacing: "-0.015em" }}
        >
          {value}
        </p>
        {sub && (
          <p
            className={`${subClass} mt-0.5`}
            style={{ color: `color-mix(in oklab, ${ink} 70%, transparent)` }}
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
        style={{ fontSize: valueSize, fontWeight: 800, letterSpacing: "-0.015em" }}
      >
        {value}
      </p>
      {sub && <p className={`${subClass} text-text-3 mt-0.5`}>{sub}</p>}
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

  const positive = data.realizedProfit >= 0;
  const pnlTone: "pnl-up" | "pnl-down" = positive ? "pnl-up" : "pnl-down";
  const arrow = positive ? "▲" : "▼";

  return (
    <div className="grid grid-cols-2 gap-2.5">
      <Tile
        label="오늘 손익"
        value={`${arrow} ${formatKrw(Math.abs(data.realizedProfit))}`}
        sub={`(${formatPercent(data.realizedProfitRate)})`}
        tone={pnlTone}
        large
      />
      <Tile
        label="거래 건수"
        value={`${data.totalCount}건`}
        sub={`매수 ${data.buyCount} · 매도 ${data.sellCount}`}
      />
      <Tile label="보유종목 평가액" value={formatKrw(balance?.stockEvalAmount ?? 0)} />
      <Tile label="주문 가능 금액" value={formatKrw(balance?.orderableCash ?? 0)} />
    </div>
  );
}
