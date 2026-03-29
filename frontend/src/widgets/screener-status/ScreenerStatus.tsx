import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import Card from "@/shared/ui/Card";
import Badge from "@/shared/ui/Badge";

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
    <Card
      title="스크리너"
      action={
        <div className="flex items-center gap-2">
          <Badge variant={data?.isRunning ? "live" : "default"}>
            {data?.isRunning ? "실행 중" : "대기"}
          </Badge>
          <span className="text-[11px] text-tx-3 num">{data?.candidateCount ?? 0}종목</span>
        </div>
      }
    >
      {data?.candidates && data.candidates.length > 0 ? (
        <div className="space-y-1">
          {data.candidates.slice(0, 5).map((c) => (
            <div
              key={c.stockCode}
              className="flex items-center justify-between py-1.5 text-[13px]"
            >
              <div className="flex items-center gap-2">
                <span className="text-tx">{c.stockName}</span>
                <span className="text-tx-3 num text-xs">{c.stockCode}</span>
              </div>
              <div className="flex items-center gap-3 num text-xs">
                <span className={c.changeRate >= 0 ? "text-lime" : "text-red"}>
                  {c.changeRate >= 0 ? "+" : ""}
                  {c.changeRate.toFixed(2)}%
                </span>
                <span className="text-tx-3">Vol {c.volumeChangeRate.toFixed(0)}%</span>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-[13px] text-tx-3 py-2">후보 종목 없음</p>
      )}
    </Card>
  );
}

export default ScreenerStatus;
