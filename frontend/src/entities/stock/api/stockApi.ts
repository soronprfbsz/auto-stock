import { apiClient, type ListResponse } from "@/shared/api/client";
import type { WatchedStock, StockPrice, ChartPoint } from "../model/types";

export const stockApi = {
    getList: () =>
        apiClient.get<ListResponse<WatchedStock>>("/stocks"),

    create: (data: { stockCode: string; stockName: string; market?: string }) =>
        apiClient.post<WatchedStock>("/stocks", data),

    remove: (stockCode: string) =>
        apiClient.delete("/stocks/" + stockCode),

    getPrice: (stockCode: string) =>
        apiClient.get<StockPrice>(`/stocks/${stockCode}/price`),

    getChart: (stockCode: string, period: string, opts?: { date?: string; from?: string; to?: string }) =>
        apiClient.get<ListResponse<ChartPoint>>(`/stocks/${stockCode}/chart`, { params: { period, ...opts } }),

    search: (q: string) =>
        apiClient.get<ListResponse<{ stockCode: string; stockName: string; market: string }>>("/stocks/search", { params: { q } }),
};
