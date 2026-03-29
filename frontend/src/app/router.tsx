import { createBrowserRouter } from "react-router-dom";

const router = createBrowserRouter([
    { path: "/", lazy: () => import("@/pages/dashboard/DashboardPage").then((m) => ({ Component: m.default })) },
    { path: "/trades", lazy: () => import("@/pages/trade-history/TradeHistoryPage").then((m) => ({ Component: m.default })) },
    { path: "/stocks", lazy: () => import("@/pages/stock-management/StockManagementPage").then((m) => ({ Component: m.default })) },
    { path: "/ai-logs", lazy: () => import("@/pages/ai-log/AiLogPage").then((m) => ({ Component: m.default })) },
    { path: "/settings", lazy: () => import("@/pages/setting/SettingPage").then((m) => ({ Component: m.default })) },
    { path: "/strategy", lazy: () => import("@/pages/strategy/StrategyPage").then((m) => ({ Component: m.default })) },
]);

export default router;
