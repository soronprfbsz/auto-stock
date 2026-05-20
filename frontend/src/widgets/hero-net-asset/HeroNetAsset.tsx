import { useQuery } from "@tanstack/react-query";
import { TrendingUp } from "lucide-react";
import dayjs from "dayjs";
import { portfolioApi } from "@/entities/portfolio";
import { Sparkline } from "@/shared/ui/Sparkline";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatPercent, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import { useFitText } from "@/shared/lib/useFitText";

export function HeroNetAsset() {
  const { data: balance, isLoading } = useQuery({
    queryKey: ["balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });
  const { data: curve } = useQuery({
    queryKey: ["equityCurve", 30],
    queryFn: () => portfolioApi.getEquityCurve(30).then((r) => r.data),
    refetchInterval: 60_000,
  });

  const netAssetText = balance ? formatKrw(balance.netAsset) : "";
  const netAssetRef = useFitText<HTMLDivElement>([netAssetText], { max: 56, min: 24 });

  if (isLoading || !balance) {
    return (
      <div className="ui-card p-7 flex items-center justify-center" style={{ minHeight: 220 }}>
        <Spinner />
      </div>
    );
  }

  const positive = balance.totalProfitLoss >= 0;
  const deltaBg = positive ? "rgba(208,50,56,.12)" : "rgba(56,200,255,.14)";
  const deltaFg = positive ? "var(--color-up)" : "var(--color-down)";
  const cashRatio = balance.totalEvalAmount > 0 ? (balance.deposit / balance.totalEvalAmount) * 100 : 0;
  const values = (curve?.items ?? []).map((p) => p.netAsset);

  return (
    <section className="ui-card p-7">
      <div className="flex items-center justify-between">
        <span className="text-[12px] font-semibold uppercase tracking-[0.04em] text-text-3">총 자산</span>
        <span className="text-[11px] text-text-3 num">{dayjs().format("YYYY-MM-DD HH:mm")} KST</span>
      </div>
      <div
        ref={netAssetRef}
        className="font-display font-black mt-3 num whitespace-nowrap"
        style={{ lineHeight: 1.05, letterSpacing: "-0.025em" }}
      >
        {netAssetText}
      </div>
      <div className="flex items-center gap-2 mt-2">
        <span
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[13px] font-bold"
          style={{ backgroundColor: deltaBg, color: deltaFg }}
        >
          <TrendingUp size={14} aria-hidden />
          {formatSignedKrwWithRate(balance.totalProfitLoss, balance.totalProfitRate)}
        </span>
        <span className="text-[11px] text-text-3">30일</span>
      </div>
      <div className="mt-4">
        <Sparkline values={values} height={92} />
      </div>
      <div className="grid grid-cols-3 gap-4 mt-3.5 pt-3.5 border-t border-line">
        <div>
          <p className="text-[11px] text-text-3">평가 금액</p>
          <p className="num text-[16px] font-bold">{formatKrw(balance.totalEvalAmount)}</p>
        </div>
        <div>
          <p className="text-[11px] text-text-3">예수금</p>
          <p className="num text-[16px] font-bold">{formatKrw(balance.deposit)}</p>
        </div>
        <div>
          <p className="text-[11px] text-text-3">현금 비중</p>
          <p className="num text-[16px] font-bold">{formatPercent(cashRatio, 2, false)}</p>
        </div>
      </div>
    </section>
  );
}
