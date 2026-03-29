import { apiClient, type ListResponse } from "@/shared/api/client";
import type { Holding, AccountBalance } from "./model";

export const portfolioApi = {
    getHoldings: () =>
        apiClient.get<ListResponse<Holding>>("/portfolios"),
    getBalance: () =>
        apiClient.get<AccountBalance>("/portfolios/balance"),
};
