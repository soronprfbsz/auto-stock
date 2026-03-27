import { apiClient, type ListResponse } from "@/shared/api/client";
import type { WatchedStock } from "./model";

export const stockApi = {
    getList: () =>
        apiClient.get<ListResponse<WatchedStock>>("/stocks"),

    create: (data: { stockCode: string; stockName: string; market?: string }) =>
        apiClient.post<WatchedStock>("/stocks", data),

    remove: (stockCode: string) =>
        apiClient.delete("/stocks/" + stockCode),
};
