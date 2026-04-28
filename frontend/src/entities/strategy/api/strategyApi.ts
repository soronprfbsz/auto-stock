import { apiClient, type ListResponse } from "@/shared/api/client";
import type { StrategyConfig, EngineParams, ScanResult } from "../model/types";

export const strategyApi = {
  // 전략/리스크 설정
  getList: async (): Promise<StrategyConfig[]> => {
    const { data } = await apiClient.get<ListResponse<StrategyConfig>>("/settings/strategy-configs");
    return data.items;
  },
  create: async (body: Omit<StrategyConfig, "id">): Promise<StrategyConfig> => {
    const { data } = await apiClient.post<StrategyConfig>("/settings/strategy-configs", body);
    return data;
  },
  update: async (id: string, body: Partial<Pick<StrategyConfig, "displayName" | "sortOrder" | "config" | "isActive">>): Promise<StrategyConfig> => {
    const { data } = await apiClient.patch<StrategyConfig>(`/settings/strategy-configs/${id}`, body);
    return data;
  },

  // 거래 환경
  getEngineParams: () =>
    apiClient.get<EngineParams>("/settings/engine-params"),

  // 초기화
  resetDefaults: () =>
    apiClient.post("/settings/reset-defaults"),

  // 전략 종목 스캔 — 비동기 (202 + 폴링)
  runScan: async (id: string): Promise<ScanResult> => {
    // 1. 스캔 요청 → 즉시 task_id 반환
    const { data: task } = await apiClient.post<{ taskId: string; status: string }>(
      `/settings/strategy-configs/${id}/scan`,
    );

    // 2. 폴링: 2초 간격, 최대 300초
    // (60종목 스캔 + KIS rate limit hit 시 backend가 2분 이상 걸리는 케이스 관찰됨)
    const maxWait = 300_000;
    const interval = 2_000;
    const start = Date.now();

    while (Date.now() - start < maxWait) {
      await new Promise((r) => setTimeout(r, interval));
      const { data: status } = await apiClient.get<{
        taskId: string;
        status: string;
        result: ScanResult | null;
        error: string | null;
      }>(`/settings/scan-tasks/${task.taskId}`);

      if (status.status === "completed" && status.result) {
        return status.result;
      }
      if (status.status === "failed") {
        throw new Error(status.error || "스캔 실패");
      }
      // status === "pending" | "running" → 계속 폴링
    }
    throw new Error("스캔 시간 초과 (5분)");
  },
};
