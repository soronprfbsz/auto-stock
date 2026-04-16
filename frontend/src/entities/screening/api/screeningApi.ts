import { apiClient } from "@/shared/api/client";
import type { ListResponse, PaginatedResponse } from "@/shared/api/client";
import type { StrategyFunnel, CandidateSummary } from "../model/types";

export const screeningApi = {
  getFunnelSummary: (params: { tab: "scheduled" | "realtime"; from?: string; to?: string }) =>
    apiClient.get<ListResponse<StrategyFunnel>>("/scan-logs/funnel-summary", { params }).then((r) => r.data),

  getCandidates: (params: { strategyType?: string; phase?: string; page: number; perPage: number; from?: string; to?: string }) =>
    apiClient.get<PaginatedResponse<CandidateSummary>>("/scan-details/candidates", { params }).then((r) => r.data),
};
