import { apiClient, type ListResponse } from "@/shared/api/client";
import type { StrategyConfig, EngineParams, RsiScanResult } from "./model";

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
  update: async (id: string, body: Partial<Pick<StrategyConfig, "displayName" | "config" | "isActive">>): Promise<StrategyConfig> => {
    const { data } = await apiClient.patch<StrategyConfig>(`/settings/strategy-configs/${id}`, body);
    return data;
  },

  // 거래 환경
  getEngineParams: () =>
    apiClient.get<EngineParams>("/settings/engine-params"),

  // 초기화
  resetDefaults: () =>
    apiClient.post("/settings/reset-defaults"),

  // RSI 모멘텀 수동 스캔
  runRsiScan: async (id: string): Promise<RsiScanResult> => {
    const { data } = await apiClient.post<RsiScanResult>(`/settings/strategy-configs/${id}/rsi-scan`);
    return data;
  },
};
