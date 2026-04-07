import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";

interface ScanDetail {
  id: string;
  scanLogId: string;
  stockCode: string;
  stockName: string;
  phase: string;
  signals: string[] | null;
  blockReason: string | null;
  score: number | null;
  detail: string;
  aiDecisionId: string | null;
  createdAt: string;
}

const PHASE_CONFIG: Record<string, { label: string; variant: "success" | "danger" | "warning" | "info" | "default" }> = {
  candidate: { label: "스크리너 후보", variant: "default" },
  signal: { label: "신호", variant: "info" },
  quality_pass: { label: "품질 통과", variant: "success" },
  quality_block: { label: "품질 차단", variant: "danger" },
  ai_pass: { label: "AI 통과", variant: "success" },
  ai_block: { label: "AI 차단", variant: "warning" },
  entry: { label: "진입", variant: "success" },
};

export function ScanDetailContent({ scanLogId, onBack }: { scanLogId: string; onBack: () => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ["scan-details", scanLogId],
    queryFn: () =>
      apiClient
        .get<{ items: ScanDetail[] }>("/scan-details", { params: { scanLogId } })
        .then((r) => r.data),
  });

  const items = data?.items ?? [];

  if (isLoading) return <Spinner />;

  return (
    <div className="space-y-4">
      <button onClick={onBack} className="flex items-center gap-1 text-xs text-tx-3 hover:text-tx-2 transition-colors">
        <ArrowLeft size={14} />
        스크리닝 로그로 돌아가기
      </button>

      {!items.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="상세 기록이 없습니다" description="이 스캔에 대한 종목별 상세가 기록되지 않았습니다" /></div>
      ) : (
        <div className="ui-card overflow-hidden">
          <div className="px-4 md:px-5 py-3 border-b border-border">
            <span className="text-sm font-semibold text-tx-2">스캔 상세</span>
            <span className="text-[11px] text-tx-3 ml-2">스크리너 후보 · 신호 · 품질 필터 · AI 결과 · 진입</span>
          </div>
          <div className="overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>종목</th>
                  <th className="text-center">단계</th>
                  <th>신호</th>
                  <th>상세 / 차단 사유</th>
                  <th className="text-right">점수</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const phaseInfo = PHASE_CONFIG[item.phase] ?? { label: item.phase, variant: "default" as const };
                  const isBlocked = item.phase.includes("block");
                  return (
                    <tr key={item.id} className={isBlocked ? "opacity-60" : ""}>
                      <td className="whitespace-nowrap">
                        {item.stockName ? (
                          <>
                            <span className="font-medium text-sm">{item.stockName}</span>
                            <span className="text-tx-3 text-xs ml-1 num">{item.stockCode}</span>
                          </>
                        ) : (
                          <span className="num text-sm">{item.stockCode}</span>
                        )}
                      </td>
                      <td className="text-center">
                        <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                      </td>
                      <td>
                        {item.signals?.length ? (
                          <div className="flex gap-1 flex-wrap">
                            {item.signals.map((s) => (
                              <span key={s} className="text-[10px] px-1.5 py-0.5 bg-blue-500/10 text-blue-400 rounded">{s}</span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-tx-3 text-xs">-</span>
                        )}
                      </td>
                      <td className="max-w-xs">
                        {item.blockReason ? (
                          <span className="text-xs text-red-400">{item.blockReason}</span>
                        ) : (
                          <span className="text-xs text-tx-3 truncate block" title={item.detail}>{item.detail}</span>
                        )}
                      </td>
                      <td className="text-right">
                        {item.score != null ? (
                          <span className="num text-sm text-gold">{item.score.toFixed(0)}</span>
                        ) : (
                          <span className="text-tx-3">-</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
