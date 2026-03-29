import { apiClient, type ListResponse } from "@/shared/api/client";
import type { Setting, TradingRule, EngineParams } from "./model";

export const settingApi = {
    getAll: () =>
        apiClient.get<ListResponse<Setting>>("/settings"),

    getTradingRules: () =>
        apiClient.get<ListResponse<TradingRule>>("/settings/trading-rules"),

    getEngineParams: () =>
        apiClient.get<EngineParams>("/settings/engine-params"),

    updateTradingRule: (id: string, body: { isActive: boolean }) =>
        apiClient.patch<TradingRule>(`/settings/trading-rules/${id}`, body),

    resetDefaults: () =>
        apiClient.post("/settings/reset-defaults"),
};
