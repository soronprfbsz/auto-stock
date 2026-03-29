import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { ToggleStrategyButton } from "@/features/strategy/toggle-strategy/ToggleStrategyButton";
import { EditStrategyForm } from "@/features/strategy/edit-strategy/EditStrategyForm";

export default function StrategyPage() {
  const [editTarget, setEditTarget] = useState<StrategyConfig | null>(null);

  const { data: configs, isLoading } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  if (isLoading) return <Spinner size="lg" />;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">전략 설정</h1>
      <div className="grid gap-4">
        {configs?.map((cfg) => (
          <Card key={cfg.id}>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-3">
                <h3 className="text-lg font-semibold">{cfg.displayName}</h3>
                <Badge variant={cfg.isActive ? "success" : "default"}>
                  {cfg.isActive ? "활성" : "비활성"}
                </Badge>
                <Badge variant="info">{cfg.category}</Badge>
              </div>
              <div className="flex gap-2">
                <button
                  className="px-3 py-1 text-sm text-blue-600 hover:bg-blue-50 rounded"
                  onClick={() => setEditTarget(cfg)}
                >
                  수정
                </button>
                <ToggleStrategyButton id={cfg.id} isActive={cfg.isActive} />
              </div>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
              <div>
                <span className="text-gray-500">전략 타입</span>
                <p className="font-medium">{(cfg.config as Record<string, unknown>).strategyType as string || "-"}</p>
              </div>
              <div>
                <span className="text-gray-500">최소 신호 수</span>
                <p className="font-medium">{(cfg.config as Record<string, unknown>).minSignalCount as number ?? "-"}</p>
              </div>
              <div>
                <span className="text-gray-500">지표 수</span>
                <p className="font-medium">
                  {(cfg.config as Record<string, unknown>).indicators
                    ? Object.keys((cfg.config as Record<string, unknown>).indicators as Record<string, unknown>).length
                    : 0}개
                </p>
              </div>
              <div>
                <span className="text-gray-500">트레일링 스탑</span>
                <p className="font-medium">
                  {((cfg.config as Record<string, unknown>).exitRules as Record<string, unknown>)?.trailingStopEnabled ? "ON" : "OFF"}
                </p>
              </div>
            </div>
            {(cfg.config as Record<string, unknown>).indicators && (
              <div className="mt-3 flex flex-wrap gap-1">
                {Object.keys((cfg.config as Record<string, unknown>).indicators as Record<string, unknown>).map((name) => (
                  <Badge key={name} variant="default">{name}</Badge>
                ))}
              </div>
            )}
          </Card>
        ))}
      </div>
      {editTarget && (
        <Modal title="전략 설정 수정" onClose={() => setEditTarget(null)}>
          <EditStrategyForm config={editTarget} onClose={() => setEditTarget(null)} />
        </Modal>
      )}
    </div>
  );
}
