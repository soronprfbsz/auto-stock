import { apiClient, type PaginatedResponse } from "@/shared/api/client";
import type { Trade, TradeStats } from "./model";

export const tradeApi = {
    getList: (params: { page?: number; perPage?: number; from?: string; to?: string }) =>
        apiClient.get<PaginatedResponse<Trade>>("/trades", { params }),

    getById: (id: string) =>
        apiClient.get<Trade>("/trades/" + id),

    getStats: () =>
        apiClient.get<TradeStats>("/trades/stats"),
};
