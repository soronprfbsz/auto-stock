import { NavLink } from "react-router-dom";

const nav = [
  { to: "/", label: "대시보드", icon: "📊", end: true },
  { to: "/trades", label: "매매 이력", icon: "📋" },
  { to: "/holdings", label: "보유 종목", icon: "💼" },
  { to: "/stocks", label: "종목 검색", icon: "🔍" },
  { to: "/disclosures", label: "공시 분석", icon: "📰" },
  { to: "/strategy", label: "전략 설정", icon: "⚙️" },
  { to: "/ai-logs", label: "AI 로그", icon: "🤖" },
  { to: "/stats", label: "매매 통계", icon: "📈" },
  { to: "/settings", label: "시스템 설정", icon: "☰", mobileHidden: true },
];

export function Sidebar() {
  return (
    <>
      {/* Desktop sidebar (xl+) */}
      <aside className="hidden xl:flex fixed inset-y-0 left-0 w-52 bg-card border-r border-border flex-col z-40">
        <div className="px-5 py-5 border-b border-border">
          <h1 className="text-sm font-bold tracking-tight">Auto Stock</h1>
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
                  isActive ? "bg-gold/10 text-gold" : "text-tx-3 hover:text-tx hover:bg-elevated"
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

      {/* Tablet sidebar (md~xl) */}
      <aside className="hidden md:flex xl:hidden fixed inset-y-0 left-0 w-14 bg-card border-r border-border flex-col items-center z-40">
        <div className="py-4 border-b border-border w-full flex justify-center">
          <span className="text-sm font-bold">SA</span>
        </div>
        <nav className="flex-1 py-3 flex flex-col items-center gap-1">
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              title={item.label}
              className={({ isActive }) =>
                `w-10 h-10 flex items-center justify-center rounded-lg text-base transition-colors ${
                  isActive ? "bg-gold/10 text-gold" : "text-tx-3 hover:text-tx hover:bg-elevated"
                }`
              }
            >
              {item.icon}
            </NavLink>
          ))}
        </nav>
      </aside>

      {/* Mobile bottom tab bar (<md) */}
      <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-card border-t border-border z-50 flex">
        {nav.filter(n => !n.mobileHidden).map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) =>
              `flex-1 flex flex-col items-center py-2 gap-0.5 text-[10px] font-medium transition-colors ${
                isActive ? "text-gold" : "text-tx-3"
              }`
            }
          >
            <span className="text-lg">{item.icon}</span>
            <span>{item.label}</span>
          </NavLink>
        ))}
      </nav>
    </>
  );
}

export default Sidebar;
