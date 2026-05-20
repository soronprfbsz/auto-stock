import { apiClient, type ListResponse } from "@/shared/api/client";
import type { Execution, Holding, AccountBalance, TodayTradesSummary, EquityCurvePoint } from "../model/types";

export const portfolioApi = {
    getHoldings: () =>
        apiClient.get<ListResponse<Holding>>("/portfolios"),
    getBalance: () =>
        apiClient.get<AccountBalance>("/portfolios/balance"),
    getTodayTrades: () =>
        apiClient.get<TodayTradesSummary>("/portfolios/today-trades"),
    getExecutions: () =>
        apiClient.get<Execution[]>("/portfolios/executions"),
    getEquityCurve: (days: number = 30) =>
        apiClient.get<ListResponse<EquityCurvePoint>>(`/portfolios/equity-curve?days=${days}`),
};
