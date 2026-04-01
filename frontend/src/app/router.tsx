import { createBrowserRouter } from "react-router-dom";

const router = createBrowserRouter([
    { path: "/", lazy: () => import("@/pages/dashboard/DashboardPage") },
    { path: "/holdings", lazy: () => import("@/pages/holdings/HoldingsPage") },
    { path: "/trades", lazy: () => import("@/pages/trade-history/TradeHistoryPage") },
    { path: "/strategy", lazy: () => import("@/pages/strategy/StrategyPage") },
    { path: "/stocks", lazy: () => import("@/pages/stock-management/StockManagementPage") },
    { path: "/stocks/:stockCode", lazy: () => import("@/pages/stock-detail/StockDetailPage") },
]);

export default router;
