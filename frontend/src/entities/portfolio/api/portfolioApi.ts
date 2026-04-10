import { apiClient, type ListResponse } from "@/shared/api/client";
import type { Execution, Holding, AccountBalance, TodayTradesSummary } from "../model/types";

export const portfolioApi = {
    getHoldings: () =>
        apiClient.get<ListResponse<Holding>>("/portfolios"),
    getBalance: () =>
        apiClient.get<AccountBalance>("/portfolios/balance"),
    getTodayTrades: () =>
        apiClient.get<TodayTradesSummary>("/portfolios/today-trades"),
    getExecutions: () =>
        apiClient.get<Execution[]>("/portfolios/executions"),
};
