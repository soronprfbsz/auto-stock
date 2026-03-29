import { useQuery } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { settingApi } from "@/entities/setting/api";

export function Component() {
  const { data: rulesData, isLoading } = useQuery({
    queryKey: ["trading-rules"],
    queryFn: () => settingApi.getTradingRules().then((r) => r.data),
  });

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">시스템 설정</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">매매 원칙 및 시스템 설정</p>
      </div>

      <div className="ui-card animate-in delay-1">
        <div className="px-4 md:px-5 py-3 border-b border-border">
          <span className="text-sm font-semibold text-tx-2">매매 원칙</span>
        </div>
        {isLoading ? (
          <Spinner />
        ) : !rulesData?.items.length ? (
          <EmptyState icon="☰" message="매매 원칙이 없습니다" description="시드 데이터가 로드되지 않았습니다" />
        ) : (
          <div className="overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>이름</th>
                  <th>유형</th>
                  <th>우선순위</th>
                  <th>상태</th>
                  <th className="hidden md:table-cell">설명</th>
                </tr>
              </thead>
              <tbody>
                {rulesData.items.map((r) => (
                  <tr key={r.id}>
                    <td className="font-medium">{r.name}</td>
                    <td className="num text-tx-2 text-xs">{r.ruleType}</td>
                    <td className="num">{r.priority}</td>
                    <td>
                      <Badge variant={r.isActive ? "success" : "default"}>
                        {r.isActive ? "활성" : "비활성"}
                      </Badge>
                    </td>
                    <td className="text-xs text-tx-3 max-w-xs truncate hidden md:table-cell">
                      {r.description || "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
