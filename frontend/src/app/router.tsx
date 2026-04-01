import { createBrowserRouter } from "react-router-dom";

const router = createBrowserRouter([
    { path: "/", lazy: () => import("@/pages/dashboard/DashboardPage") },
    { path: "/trades", lazy: () => import("@/pages/trade-history/TradeHistoryPage") },
    { path: "/holdings", lazy: () => import("@/pages/holdings/HoldingsPage") },
    { path: "/stocks", lazy: () => import("@/pages/stock-management/StockManagementPage") },
    { path: "/stocks/:stockCode", lazy: () => import("@/pages/stock-detail/StockDetailPage") },
    { path: "/disclosures", lazy: () => import("@/pages/disclosure/DisclosurePage") },
    { path: "/strategy", lazy: () => import("@/pages/strategy/StrategyPage") },
    { path: "/ai-logs", lazy: () => import("@/pages/ai-log/AiLogPage") },
    { path: "/stats", lazy: () => import("@/pages/stats/StatsPage") },
    { path: "/settings", lazy: () => import("@/pages/setting/SettingPage") },
]);

export default router;
