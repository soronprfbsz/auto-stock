import { NavLink } from "react-router-dom";

const nav = [
  { to: "/", label: "대시보드", end: true },
  { to: "/trades", label: "매매 이력" },
  { to: "/stocks", label: "종목 관리" },
  { to: "/strategy", label: "전략 설정" },
  { to: "/ai-logs", label: "AI 로그" },
  { to: "/settings", label: "시스템 설정" },
];

export function Sidebar() {
  return (
    <aside className="fixed inset-y-0 left-0 w-56 bg-surface border-r border-border flex flex-col z-40">
      <div className="h-14 flex items-center gap-2.5 px-5 border-b border-border">
        <div className="w-6 h-6 rounded-md bg-blue flex items-center justify-center text-[10px] font-bold text-white">S</div>
        <span className="text-sm font-semibold tracking-tight">StockAuto</span>
        <span className="ml-auto text-[10px] text-tx-3 num">v1.0</span>
      </div>
      <nav className="flex-1 py-2 px-2">
        {nav.map((n) => (
          <NavLink
            key={n.to}
            to={n.to}
            end={n.end}
            className={({ isActive }) =>
              `flex items-center h-8 px-3 rounded-lg text-[13px] font-medium transition-colors ${
                isActive ? "bg-surface-2 text-tx" : "text-tx-3 hover:text-tx-2 hover:bg-surface-2/50"
              }`
            }
          >
            {n.label}
          </NavLink>
        ))}
      </nav>
      <div className="px-4 py-3 border-t border-border">
        <div className="flex items-center gap-2 text-[11px] text-tx-3">
          <span className="w-1.5 h-1.5 rounded-full bg-lime pulse-dot" />
          실전 모드
        </div>
      </div>
    </aside>
  );
}
export default Sidebar;
