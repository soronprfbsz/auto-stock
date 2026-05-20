// frontend/src/pages/dashboard/DashboardPage.tsx
import { HeroNetAsset } from "@/widgets/hero-net-asset";
import { TodayBento } from "@/widgets/today-bento";
import { StrategyRope } from "@/widgets/strategy-rope";
import { TodayByStock } from "@/widgets/today-by-stock";
import { HoldingsHeatmap } from "@/widgets/holdings-heatmap";
import { ExecutionTimeline } from "@/widgets/execution-timeline";

export function Component() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-[1.65fr_1fr] gap-4">
        <HeroNetAsset />
        <TodayBento />
      </div>
      <StrategyRope />
      <div className="grid grid-cols-1 lg:grid-cols-[4fr_6fr] gap-4">
        <TodayByStock />
        <HoldingsHeatmap />
      </div>
      <ExecutionTimeline />
    </div>
  );
}
