import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import Card from "@/shared/ui/Card";
import Badge from "@/shared/ui/Badge";
import { formatDateTime } from "@/shared/lib/format-date";

interface ScreenerCandidate {
  stockCode: string;
  stockName: string;
  currentPrice: number;
  changeRate: number;
  volumeChangeRate: number;
}

interface ScreenerStatusData {
  isRunning: boolean;
  candidateCount: number;
  lastScreenedAt: string | null;
  candidates: ScreenerCandidate[];
}

export function ScreenerStatus() {
  const { data } = useQuery({
    queryKey: ["screener", "status"],
    queryFn: async () => {
      const { data } = await apiClient.get<ScreenerStatusData>("/screener/status");
      return data;
    },
    refetchInterval: 30_000,
  });

  return (
    <Card title="스크리너 현황">
      <div className="flex items-center gap-3 mb-4">
        <Badge variant={data?.isRunning ? "live" : "default"}>
          {data?.isRunning ? "실행 중" : "대기"}
        </Badge>
        <span className="text-xs text-text-muted font-mono">
          후보 {data?.candidateCount ?? 0}종목
        </span>
        {data?.lastScreenedAt && (
          <span className="text-[10px] text-text-muted ml-auto">
            {formatDateTime(data.lastScreenedAt)}
          </span>
        )}
      </div>
      {data?.candidates && data.candidates.length > 0 && (
        <div className="space-y-1.5">
          {data.candidates.slice(0, 5).map((c) => (
            <div
              key={c.stockCode}
              className="flex items-center justify-between py-1.5 px-3 rounded-lg bg-midnight/50 text-sm"
            >
              <div>
                <span className="font-medium text-text-primary">{c.stockName}</span>
                <span className="text-text-muted text-xs ml-2 font-mono">{c.stockCode}</span>
              </div>
              <div className="flex gap-4 font-mono text-xs">
                <span className={c.changeRate >= 0 ? "text-profit" : "text-loss"}>
                  {c.changeRate >= 0 ? "+" : ""}
                  {c.changeRate.toFixed(2)}%
                </span>
                <span className="text-text-muted">Vol {c.volumeChangeRate.toFixed(0)}%</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
