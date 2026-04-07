import { apiClient, type PaginatedResponse, type ListResponse } from "@/shared/api/client";
import type { Trade, TradeStats, DailyPnl, StockStats } from "./model";

export const tradeApi = {
    getList: (params: { page?: number; perPage?: number; from?: string; to?: string; stockCode?: string; strategyType?: string }) =>
        apiClient.get<PaginatedResponse<Trade>>("/trades", { params }),

    getById: (id: string) =>
        apiClient.get<Trade>("/trades/" + id),

    getStats: (strategyType?: string) =>
        apiClient.get<TradeStats>("/trades/stats", { params: strategyType ? { strategyType } : {} }),

    getDailyPnl: (days?: number, strategyType?: string) =>
        apiClient.get<ListResponse<DailyPnl>>("/trades/daily-pnl", {
            params: {
                days: days ?? 30,
                ...(strategyType ? { strategyType } : {}),
            },
        }),

    getStatsByStock: (stockCode?: string, strategyType?: string, period?: string) =>
        apiClient.get<ListResponse<StockStats>>("/trades/stats-by-stock", {
            params: {
                ...(stockCode ? { stockCode } : {}),
                ...(strategyType ? { strategyType } : {}),
                ...(period ? { period } : {}),
            },
        }),
};
