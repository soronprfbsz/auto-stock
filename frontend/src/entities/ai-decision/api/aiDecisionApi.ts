import { apiClient, type PaginatedResponse } from "@/shared/api/client";
import type { AiDecision } from "../model/types";

export const aiDecisionApi = {
    getList: (params: { page?: number; perPage?: number; stockCode?: string; strategyType?: string; from?: string; to?: string }) =>
        apiClient.get<PaginatedResponse<AiDecision>>("/ai-logs", { params }),

    getById: (id: string) =>
        apiClient.get<AiDecision>("/ai-logs/" + id),
};
