import { NavLink } from "react-router-dom";

const NAV_ITEMS = [
    { path: "/", label: "대시보드" },
    { path: "/trades", label: "매매 이력" },
    { path: "/stocks", label: "종목 관리" },
    { path: "/ai-logs", label: "AI 로그" },
    { path: "/settings", label: "설정" },
    { path: "/strategy", label: "전략 설정" },
];

export default function Sidebar() {
    return (
        <aside className="flex h-screen w-56 flex-col border-r bg-gray-50">
            <div className="p-4 text-lg font-bold text-blue-700">Stock Auto</div>
            <nav className="flex-1 space-y-1 p-2">
                {NAV_ITEMS.map((item) => (
                    <NavLink
                        key={item.path}
                        to={item.path}
                        end={item.path === "/"}
                        className={({ isActive }) =>
                            `block rounded-md px-3 py-2 text-sm ${isActive ? "bg-blue-100 font-medium text-blue-700" : "text-gray-600 hover:bg-gray-100"}`
                        }
                    >
                        {item.label}
                    </NavLink>
                ))}
            </nav>
        </aside>
    );
}
