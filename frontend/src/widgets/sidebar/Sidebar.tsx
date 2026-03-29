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
    <aside className="fixed inset-y-0 left-0 w-52 bg-card border-r border-border flex flex-col z-40">
      <div className="px-5 py-5 border-b border-border">
        <h1 className="text-sm font-bold tracking-tight">Stock Auto</h1>
        <p className="text-[11px] text-tx-3 mt-0.5">AI 자동매매 시스템</p>
      </div>
      <nav className="flex-1 py-3 px-2.5 space-y-0.5">
        {nav.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) =>
              `block px-3 py-2 rounded-lg text-[13px] font-medium transition-colors ${
                isActive ? "bg-blue/10 text-blue" : "text-tx-3 hover:text-tx hover:bg-elevated"
              }`
            }
          >
            {item.label}
          </NavLink>
        ))}
      </nav>
      <div className="px-5 py-3 border-t border-border text-[11px] text-tx-3">
        <span className="inline-block w-1.5 h-1.5 rounded-full bg-green animate-pulse mr-1.5 align-middle" />
        v1.0
      </div>
    </aside>
  );
}

export default Sidebar;
