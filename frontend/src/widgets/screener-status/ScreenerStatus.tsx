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
      <div className="flex items-center gap-3 mb-3">
        <Badge variant={data?.isRunning ? "success" : "default"}>
          {data?.isRunning ? "실행 중" : "대기"}
        </Badge>
        <span className="text-sm text-gray-500">
          후보 {data?.candidateCount ?? 0}종목
        </span>
        {data?.lastScreenedAt && (
          <span className="text-xs text-gray-400">
            최근: {formatDateTime(data.lastScreenedAt)}
          </span>
        )}
      </div>
      {data?.candidates && data.candidates.length > 0 && (
        <div className="space-y-1">
          {data.candidates.slice(0, 5).map((c) => (
            <div
              key={c.stockCode}
              className="flex items-center justify-between text-sm py-1 border-b border-gray-100"
            >
              <span className="font-medium">
                {c.stockName} ({c.stockCode})
              </span>
              <div className="flex gap-3">
                <span className={c.changeRate >= 0 ? "text-red-500" : "text-blue-500"}>
                  {c.changeRate >= 0 ? "+" : ""}
                  {c.changeRate.toFixed(2)}%
                </span>
                <span className="text-gray-500">
                  거래량 {c.volumeChangeRate.toFixed(0)}%
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
