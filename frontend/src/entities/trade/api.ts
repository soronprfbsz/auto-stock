import { apiClient, type PaginatedResponse, type ListResponse } from "@/shared/api/client";
import type { Trade, TradeStats, DailyPnl, StockStats } from "./model";

export const tradeApi = {
    getList: (params: { page?: number; perPage?: number; from?: string; to?: string }) =>
        apiClient.get<PaginatedResponse<Trade>>("/trades", { params }),

    getById: (id: string) =>
        apiClient.get<Trade>("/trades/" + id),

    getStats: () =>
        apiClient.get<TradeStats>("/trades/stats"),

    getDailyPnl: (days?: number) =>
        apiClient.get<ListResponse<DailyPnl>>("/trades/daily-pnl", { params: { days: days ?? 30 } }),

    getStatsByStock: () =>
        apiClient.get<ListResponse<StockStats>>("/trades/stats-by-stock"),
};
