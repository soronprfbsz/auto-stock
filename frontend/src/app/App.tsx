import { Outlet, RouterProvider } from "react-router-dom";
import { createBrowserRouter } from "react-router-dom";
import Providers from "./providers";
import Sidebar from "@/widgets/sidebar/Sidebar";

function Layout() {
    return (
        <div className="flex h-screen bg-gray-100">
            <Sidebar />
            <main className="flex-1 overflow-auto p-6">
                <Outlet />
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
