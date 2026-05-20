import { useEffect } from "react";
import { Outlet, RouterProvider, createBrowserRouter } from "react-router-dom";
import Providers from "./providers";
import { Sidebar } from "@/widgets/sidebar";
import { PageTopbar } from "@/widgets/page-topbar";
import { useSidebarStore } from "@/shared/store/sidebarStore";

function Layout() {
  const collapsed = useSidebarStore((s) => s.collapsed);
  useEffect(() => {
    document.documentElement.style.setProperty(
      "--sidebar-w",
      collapsed ? "48px" : "208px",
    );
  }, [collapsed]);

  return (
    <div className="min-h-screen bg-bg">
      <Sidebar />
      {/* pb-16 on mobile for bottom tab bar space */}
      <main className="min-h-screen pb-16 md:pb-0 md:ml-[var(--sidebar-w)] transition-[margin] duration-150">
        <PageTopbar />
        <div className="px-4 md:px-6 xl:px-8 py-4 md:py-6 max-w-[1600px] mx-auto">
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
      { path: "/holdings", lazy: () => import("@/pages/holdings/HoldingsPage") },
      { path: "/trades", lazy: () => import("@/pages/trade-history/TradeHistoryPage") },
      { path: "/analysis", lazy: () => import("@/pages/analysis/AnalysisPage") },
      { path: "/strategy", lazy: () => import("@/pages/strategy/StrategyPage") },
      { path: "/stocks", lazy: () => import("@/pages/stock-management/StockManagementPage") },
      { path: "/stocks/:stockCode", lazy: () => import("@/pages/stock-detail/StockDetailPage") },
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
