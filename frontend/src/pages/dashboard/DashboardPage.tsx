// frontend/src/pages/dashboard/DashboardPage.tsx
import { DashboardTopbar } from "@/widgets/dashboard-topbar";
import { HeroNetAsset } from "@/widgets/hero-net-asset";
import { TodayBento } from "@/widgets/today-bento";
import { StrategyRope } from "@/widgets/strategy-rope";
import { TodayByStock } from "@/widgets/today-by-stock";
import { HoldingsHeatmap } from "@/widgets/holdings-heatmap";
import { ExecutionTimeline } from "@/widgets/execution-timeline";

export function Component() {
  return (
    <div className="flex flex-col min-h-screen bg-bg">
      <DashboardTopbar />
      <main className="px-6 md:px-9 pt-6 pb-16 space-y-4">
        <div className="grid grid-cols-1 lg:grid-cols-[1.65fr_1fr] gap-4">
          <HeroNetAsset />
          <TodayBento />
        </div>
        <StrategyRope />
        <div className="grid grid-cols-1 lg:grid-cols-[1.25fr_1fr] gap-4">
          <TodayByStock />
          <HoldingsHeatmap />
        </div>
        <ExecutionTimeline />
      </main>
    </div>
  );
}
