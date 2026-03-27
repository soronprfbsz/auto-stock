import { apiClient, type ListResponse } from "@/shared/api/client";
import type { Setting, TradingRule } from "./model";

export const settingApi = {
    getAll: () =>
        apiClient.get<ListResponse<Setting>>("/settings"),

    getTradingRules: () =>
        apiClient.get<ListResponse<TradingRule>>("/settings/trading-rules"),
};
