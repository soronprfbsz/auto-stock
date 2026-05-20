import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { formatDateTime } from "@/shared/lib/format-date";

interface Candidate { stockCode: string; stockName: string; currentPrice: number; changeRate: number; volumeChangeRate: number; }
interface StatusData { isRunning: boolean; candidateCount: number; lastScreenedAt: string | null; candidates: Candidate[]; }

export function ScreenerStatus() {
  const { data } = useQuery({
    queryKey: ["screener", "status"],
    queryFn: async () => { const { data } = await apiClient.get<StatusData>("/screener/status"); return data; },
    refetchInterval: 15_000,
  });

  return (
    <Card title="스크리너 현황" className="h-full">
      <div className="flex items-center gap-2 mb-3">
        <Badge variant={data?.isRunning ? "live" : "default"}>{data?.isRunning ? "실행 중" : "대기"}</Badge>
        <span className="text-xs text-text-3 num">후보 {data?.candidateCount ?? 0}종목</span>
        {data?.lastScreenedAt && <span className="text-[11px] text-text-3 ml-auto">{formatDateTime(data.lastScreenedAt)}</span>}
      </div>
      {data?.candidates?.length ? (
        <div className="space-y-1">
          {data.candidates.slice(0, 5).map((c) => (
            <div key={c.stockCode} className="flex flex-col sm:flex-row sm:items-center sm:justify-between py-1.5 px-3 rounded-lg bg-bg text-[13px] gap-0.5 sm:gap-0">
              <div>
                <span className="font-medium">{c.stockName}</span>
                <span className="text-text-3 text-xs ml-1.5 num">{c.stockCode}</span>
              </div>
              <div className="flex gap-3 num text-xs">
                <span className={c.changeRate >= 0 ? "c-up" : "c-down"}>{c.changeRate >= 0 ? "+" : ""}{c.changeRate.toFixed(2)}%</span>
                <span className="text-text-3">Vol {c.volumeChangeRate.toFixed(0)}%</span>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState icon="📡" message="스크리닝 대기 중" description="다음 스크리닝 실행 시 후보 종목이 표시됩니다" className="py-6" />
      )}
    </Card>
  );
}

export default ScreenerStatus;
