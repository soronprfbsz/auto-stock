// frontend/src/widgets/sidebar/Sidebar.tsx
import { NavLink } from "react-router-dom";
import {
  BarChart3,
  Briefcase,
  ChevronLeft,
  ChevronRight,
  LayoutGrid,
  ListOrdered,
  Search,
  Settings,
} from "lucide-react";
import { useSidebarStore } from "@/shared/store/sidebarStore";

const nav = [
  { to: "/", label: "대시보드", Icon: LayoutGrid, end: true },
  { to: "/holdings", label: "보유 종목", Icon: Briefcase },
  { to: "/trades", label: "매매 이력", Icon: ListOrdered },
  { to: "/analysis", label: "분석", Icon: BarChart3 },
  { to: "/strategy", label: "전략 설정", Icon: Settings },
  { to: "/stocks", label: "종목 검색", Icon: Search },
];

export function Sidebar() {
  const collapsed = useSidebarStore((s) => s.collapsed);
  const toggle = useSidebarStore((s) => s.toggle);

  return (
    <>
      {/* Desktop / tablet sidebar (md+) */}
      <aside
        className="hidden md:flex fixed inset-y-0 left-0 bg-surface border-r border-line flex-col z-40 transition-[width] duration-150"
        style={{ width: collapsed ? 48 : 208 }}
      >
        {/* Header — logo badge + product name */}
        <div className="h-16 border-b border-line flex items-center px-3 gap-2.5">
          <div
            className="w-8 h-8 rounded-full bg-brand flex items-center justify-center text-[14px] font-bold shrink-0"
            style={{ color: "var(--color-brand-ink)" }}
            aria-label="Auto Stock 로고"
          >
            A
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <p className="text-sm font-bold tracking-tight truncate">Auto Stock</p>
              <p className="text-[11px] text-text-3 truncate">AI 자동매매 시스템</p>
            </div>
          )}
        </div>

        {/* Menu */}
        <nav className="flex-1 py-3 px-1.5 space-y-0.5">
          {nav.map(({ to, label, Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              title={collapsed ? label : undefined}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-[13px] font-medium transition-colors ${
                  isActive
                    ? "bg-brand/15 text-brand"
                    : "text-text-3 hover:text-text hover:bg-surface-2"
                } ${collapsed ? "justify-center" : ""}`
              }
            >
              <Icon size={16} aria-hidden />
              {!collapsed && <span className="truncate">{label}</span>}
            </NavLink>
          ))}
        </nav>

        {/* Collapse toggle */}
        <button
          onClick={toggle}
          aria-label={collapsed ? "사이드바 펼치기" : "사이드바 접기"}
          className="border-t border-line h-10 flex items-center justify-center text-text-3 hover:text-text hover:bg-surface-2"
        >
          {collapsed ? <ChevronRight size={16} aria-hidden /> : <ChevronLeft size={16} aria-hidden />}
        </button>
      </aside>

      {/* Mobile bottom tab bar (<md) — unchanged */}
      <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-surface border-t border-line z-50 flex">
        {nav.map(({ to, label, Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              `flex-1 flex flex-col items-center py-2 gap-0.5 text-[10px] font-medium transition-colors ${
                isActive ? "text-brand" : "text-text-3"
              }`
            }
          >
            <Icon size={18} aria-hidden />
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>
    </>
  );
}
