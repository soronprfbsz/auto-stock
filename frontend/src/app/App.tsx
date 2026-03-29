import { Outlet, RouterProvider, createBrowserRouter } from "react-router-dom";
import Providers from "./providers";
import { Sidebar } from "@/widgets/sidebar/Sidebar";

function Layout() {
    return (
        <div className="min-h-screen bg-midnight">
            <Sidebar />
            <main className="ml-60 min-h-screen">
                <div className="p-8 max-w-[1400px] mx-auto">
                    <Outlet />
                </div>
            </main>
        </div>
    );
}

const router = createBrowserRouter([
    {
        element: <Layout />,
        children: [
            { path: "/", lazy: () => import("@/pages/dashboard/DashboardPage") },
            { path: "/trades", lazy: () => import("@/pages/trade-history/TradeHistoryPage") },
            { path: "/stocks", lazy: () => import("@/pages/stock-management/StockManagementPage") },
            { path: "/strategy", lazy: () => import("@/pages/strategy/StrategyPage") },
            { path: "/ai-logs", lazy: () => import("@/pages/ai-log/AiLogPage") },
            { path: "/settings", lazy: () => import("@/pages/setting/SettingPage") },
        ],
    },
]);

export default function App() {
    return (
        <Providers>
            <RouterProvider router={router} />
        </Providers>
    );
}
