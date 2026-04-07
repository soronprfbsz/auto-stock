import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";

export function PortfolioSummary() {
  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const totalEvalAmount = balanceData?.totalEvalAmount ?? 0;
  const deposit = balanceData?.deposit ?? 0;
  const nextDaySettlementAmount = balanceData?.nextDaySettlementAmount ?? 0;
  const d2SettlementAmount = balanceData?.d2SettlementAmount ?? 0;
  const netAsset = balanceData?.netAsset ?? 0;
  const holdingCount = balanceData?.items?.length ?? 0;

  // 총 손익 = KIS API가 직접 제공하는 평가손익
  const totalPnl = balanceData?.totalProfitLoss ?? 0;

  const pnlColor = getPnlClass(totalPnl);
  const nextDayColor = getPnlClass(nextDaySettlementAmount);
  const d2Color = getPnlClass(d2SettlementAmount);

  return (
    <div className="grid grid-cols-2 md:grid-cols-6 gap-2 md:gap-3">
      <StatCard label="총 평가금액" value={formatKrw(totalEvalAmount)} mono />
      <StatCard
        label="총손익"
        value={formatKrw(totalPnl)}
        mono
        colorClass={pnlColor}
        note={holdingCount > 0 ? `순자산 ${formatKrw(netAsset)}` : undefined}
      />
      <StatCard
        label="예수금"
        value={formatKrw(deposit)}
        mono
      />
      <StatCard
        label="D+1 정산"
        value={formatKrw(nextDaySettlementAmount)}
        mono
        colorClass={nextDayColor}
      />
      <StatCard
        label="D+2 정산"
        value={formatKrw(d2SettlementAmount)}
        mono
        colorClass={d2Color}
        note="KIS 가수도정산 기준"
      />
      <StatCard label="보유 종목" value={`${holdingCount}`} unit="종목" />
    </div>
  );
}

function StatCard({
  label,
  value,
  note,
  unit,
  dim,
  mono,
  colorClass,
}: {
  label: string;
  value: string;
  note?: string;
  unit?: string;
  dim?: boolean;
  mono?: boolean;
  colorClass?: string;
}) {
  return (
    <div className="ui-card p-3 md:p-4">
      <p className="text-xs text-tx-3 font-medium mb-2">{label}</p>
      <p
        className={`text-lg font-bold ${mono ? "num" : ""} ${dim ? "text-tx-3" : ""} ${colorClass ?? ""}`}
      >
        {value}
        {unit && (
          <span className="text-sm font-normal text-tx-3 ml-1">{unit}</span>
        )}
      </p>
      {note && (
        <p className="text-[11px] text-tx-3 mt-0.5 opacity-60">{note}</p>
      )}
    </div>
  );
}

export default PortfolioSummary;
