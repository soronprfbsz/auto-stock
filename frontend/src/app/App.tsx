import { Outlet, RouterProvider, createBrowserRouter } from "react-router-dom";
import Providers from "./providers";
import { Sidebar } from "@/widgets/sidebar/Sidebar";

function Layout() {
  return (
    <div className="min-h-screen bg-void">
      <Sidebar />
      <main className="ml-56 min-h-screen">
        <div className="px-8 py-6 max-w-[1360px]">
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
            { path: "/", lazy: () => import("@/pages/dashboard/DashboardPage").then((m) => ({ Component: m.default })) },
            { path: "/trades", lazy: () => import("@/pages/trade-history/TradeHistoryPage").then((m) => ({ Component: m.default })) },
            { path: "/stocks", lazy: () => import("@/pages/stock-management/StockManagementPage").then((m) => ({ Component: m.default })) },
            { path: "/strategy", lazy: () => import("@/pages/strategy/StrategyPage").then((m) => ({ Component: m.default })) },
            { path: "/ai-logs", lazy: () => import("@/pages/ai-log/AiLogPage").then((m) => ({ Component: m.default })) },
            { path: "/settings", lazy: () => import("@/pages/setting/SettingPage").then((m) => ({ Component: m.default })) },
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
