import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Toggle } from "@/shared/ui/Toggle";
import { settingApi } from "@/entities/setting/api";

const RULE_TYPE: Record<string, { label: string; color: string }> = {
  risk:      { label: "리스크",  color: "text-red bg-red/10" },
  position:  { label: "포지션",  color: "text-amber bg-amber/10" },
  indicator: { label: "지표",    color: "text-blue bg-blue/10" },
  general:   { label: "일반",    color: "text-tx-3 bg-elevated" },
};

export function Component() {
  const queryClient = useQueryClient();

  const { data: rulesData, isLoading } = useQuery({
    queryKey: ["trading-rules"],
    queryFn: () => settingApi.getTradingRules().then((r) => r.data),
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      settingApi.updateTradingRule(id, { isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trading-rules"] }),
  });

  const activeCount = rulesData?.items.filter((r) => r.isActive).length ?? 0;
  const totalCount = rulesData?.items?.length ?? 0;

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">시스템 설정</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">매매 원칙 및 시스템 설정</p>
      </div>

      <div className="ui-card animate-in delay-1">
        <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
          <span className="text-sm font-semibold text-tx-2">매매 원칙</span>
          {totalCount > 0 && (
            <span className="text-xs text-tx-3">
              활성 <span className="num text-tx-2">{activeCount}</span>
              <span className="mx-1 opacity-30">/</span>
              전체 <span className="num text-tx-2">{totalCount}</span>
            </span>
          )}
        </div>

        {isLoading ? (
          <Spinner />
        ) : !rulesData?.items?.length ? (
          <EmptyState icon="☰" message="매매 원칙이 없습니다" description="시드 데이터가 로드되지 않았습니다" />
        ) : (
          <div className="divide-y divide-border">
            {rulesData.items.map((rule) => {
              const typeStyle = RULE_TYPE[rule.ruleType] ?? RULE_TYPE.general;
              return (
                <div
                  key={rule.id}
                  className={`flex items-center gap-4 px-4 md:px-5 py-4 transition-opacity ${
                    !rule.isActive ? "opacity-50" : ""
                  }`}
                >
                  {/* Priority indicator */}
                  <div className="w-6 h-6 rounded-md bg-elevated flex items-center justify-center shrink-0">
                    <span className="text-[11px] num text-tx-3 font-semibold">{rule.priority}</span>
                  </div>

                  {/* Rule info */}
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5 mb-0.5">
                      <span className="text-sm font-medium">{rule.name}</span>
                      <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-md ${typeStyle.color}`}>
                        {typeStyle.label}
                      </span>
                    </div>
                    {rule.description && (
                      <p className="text-xs text-tx-3 truncate">{rule.description}</p>
                    )}
                  </div>

                  {/* Toggle */}
                  <Toggle
                    checked={rule.isActive}
                    onChange={() =>
                      toggleMutation.mutate({ id: rule.id, isActive: !rule.isActive })
                    }
                    disabled={toggleMutation.isPending}
                  />
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
