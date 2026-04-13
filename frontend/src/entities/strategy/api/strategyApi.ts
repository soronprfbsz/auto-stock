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

  // 전략 종목 스캔 (공시/RSI 등 strategy_type에 따라 자동 분기)
  runScan: async (id: string): Promise<ScanResult> => {
    const { data } = await apiClient.post<ScanResult>(`/settings/strategy-configs/${id}/scan`);
    return data;
  },
};
