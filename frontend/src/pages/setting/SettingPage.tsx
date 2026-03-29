import { useQuery } from "@tanstack/react-query";
import Spinner from "@/shared/ui/Spinner";
import Badge from "@/shared/ui/Badge";
import { settingApi } from "@/entities/setting/api";

export function Component() {
  const { data: rulesData, isLoading } = useQuery({
    queryKey: ["trading-rules"],
    queryFn: () => settingApi.getTradingRules().then((r) => r.data),
  });

  return (
    <div className="space-y-5">
      <div className="animate-enter">
        <h1 className="text-lg font-semibold text-tx">시스템 설정</h1>
      </div>

      <div className="v-card animate-enter delay-1">
        <div className="px-4 py-3 border-b border-white/[0.06]">
          <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3">매매 원칙</span>
        </div>
        {isLoading ? (
          <div className="flex justify-center p-12">
            <Spinner />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="v-table">
              <thead>
                <tr>
                  <th>이름</th>
                  <th>유형</th>
                  <th>우선순위</th>
                  <th>상태</th>
                  <th>설명</th>
                </tr>
              </thead>
              <tbody>
                {rulesData?.items.map((r) => (
                  <tr key={r.id}>
                    <td className="font-medium text-tx">{r.name}</td>
                    <td className="num text-tx-2 text-xs">{r.ruleType}</td>
                    <td className="num text-tx">{r.priority}</td>
                    <td>
                      <Badge
                        label={r.isActive ? "활성" : "비활성"}
                        variant={r.isActive ? "success" : "default"}
                      />
                    </td>
                    <td className="text-xs text-tx-3 max-w-xs truncate">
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
