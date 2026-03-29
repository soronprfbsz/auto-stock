export interface StrategyConfig {
  id: string;
  name: string;
  displayName: string;
  category: string;
  config: Record<string, unknown>;
  isActive: boolean;
}
