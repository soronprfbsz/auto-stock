import { apiClient, type ListResponse } from "@/shared/api/client";
import type { Holding } from "./model";

export const portfolioApi = {
    getHoldings: () =>
        apiClient.get<ListResponse<Holding>>("/portfolios"),
};
