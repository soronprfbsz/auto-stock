import { apiClient } from "@/shared/api/client";
import type { StrategyConfig } from "./model";

interface ListResponse<T> {
  items: T[];
}

export const strategyApi = {
  getList: async (): Promise<StrategyConfig[]> => {
    const { data } = await apiClient.get<ListResponse<StrategyConfig>>("/settings/strategy-configs");
    return data.items;
  },
  create: async (body: Omit<StrategyConfig, "id">): Promise<StrategyConfig> => {
    const { data } = await apiClient.post<StrategyConfig>("/settings/strategy-configs", body);
    return data;
  },
  update: async (id: string, body: Partial<Pick<StrategyConfig, "displayName" | "config" | "isActive">>): Promise<StrategyConfig> => {
    const { data } = await apiClient.patch<StrategyConfig>(`/settings/strategy-configs/${id}`, body);
    return data;
  },
};
