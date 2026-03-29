import { NavLink } from "react-router-dom";

const navItems = [
    { path: "/", label: "대시보드", icon: "◆" },
    { path: "/trades", label: "매매 이력", icon: "⇄" },
    { path: "/stocks", label: "종목 관리", icon: "◎" },
    { path: "/strategy", label: "전략 설정", icon: "⚙" },
    { path: "/ai-logs", label: "AI 로그", icon: "◈" },
    { path: "/settings", label: "시스템 설정", icon: "☰" },
];

export function Sidebar() {
    return (
        <aside className="fixed left-0 top-0 bottom-0 w-60 bg-surface/50 backdrop-blur-xl border-r border-border flex flex-col z-40">
            {/* Logo */}
            <div className="px-6 py-6 border-b border-border">
                <div className="flex items-center gap-3">
                    <div className="w-8 h-8 rounded-lg bg-accent/20 border border-accent/30 flex items-center justify-center text-accent font-mono text-sm font-bold">
                        SA
                    </div>
                    <div>
                        <h1 className="text-sm font-bold tracking-tight">Stock Auto</h1>
                        <p className="text-[10px] text-text-muted font-mono tracking-widest uppercase">
                            AI Trading
                        </p>
                    </div>
                </div>
            </div>

            {/* Navigation */}
            <nav className="flex-1 py-4 px-3 space-y-1">
                {navItems.map((item) => (
                    <NavLink
                        key={item.path}
                        to={item.path}
                        end={item.path === "/"}
                        className={({ isActive }) =>
                            `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 group ${
                                isActive
                                    ? "bg-accent/10 text-accent border-l-2 border-accent shadow-[0_0_15px_rgba(6,182,212,0.08)]"
                                    : "text-text-muted hover:text-text-secondary hover:bg-elevated/30 border-l-2 border-transparent"
                            }`
                        }
                    >
                        <span className="text-base opacity-60 group-hover:opacity-100 transition-opacity">
                            {item.icon}
                        </span>
                        {item.label}
                    </NavLink>
                ))}
            </nav>

            {/* Footer */}
            <div className="px-6 py-4 border-t border-border">
                <div className="flex items-center gap-2 text-xs text-text-muted">
                    <span className="w-1.5 h-1.5 rounded-full bg-profit animate-pulse" />
                    <span className="font-mono">v1.0</span>
                </div>
            </div>
        </aside>
    );
}

export default Sidebar;
