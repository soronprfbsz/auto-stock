import { createBrowserRouter } from "react-router-dom";

const router = createBrowserRouter([
    {
        path: "/",
        lazy: () => import("@/pages/dashboard/DashboardPage"),
    },
    {
        path: "/trades",
        lazy: () => import("@/pages/trade-history/TradeHistoryPage"),
    },
    {
        path: "/stocks",
        lazy: () => import("@/pages/stock-management/StockManagementPage"),
    },
    {
        path: "/ai-logs",
        lazy: () => import("@/pages/ai-log/AiLogPage"),
    },
    {
        path: "/settings",
        lazy: () => import("@/pages/setting/SettingPage"),
    },
    {
        path: "/strategy",
        lazy: () => import("@/pages/strategy/StrategyPage"),
    },
]);

export default router;
