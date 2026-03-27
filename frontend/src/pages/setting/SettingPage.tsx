import { useQuery } from "@tanstack/react-query";
import Card from "@/shared/ui/Card";
import Spinner from "@/shared/ui/Spinner";
import Badge from "@/shared/ui/Badge";
import { settingApi } from "@/entities/setting/api";

export function Component() {
    const { data: rulesData, isLoading } = useQuery({
        queryKey: ["trading-rules"],
        queryFn: () => settingApi.getTradingRules().then((r) => r.data),
    });

    return (
        <div className="space-y-4">
            <h1 className="text-xl font-bold">설정</h1>
            <Card title="매매 원칙">
                {isLoading ? (
                    <Spinner />
                ) : (
                    <table className="w-full text-left text-sm">
                        <thead className="border-b bg-gray-50 text-xs text-gray-500">
                            <tr>
                                <th className="px-3 py-2">이름</th>
                                <th className="px-3 py-2">유형</th>
                                <th className="px-3 py-2">우선순위</th>
                                <th className="px-3 py-2">상태</th>
                                <th className="px-3 py-2">설명</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rulesData?.items.map((r) => (
                                <tr key={r.id} className="border-b hover:bg-gray-50">
                                    <td className="px-3 py-2 font-medium">{r.name}</td>
                                    <td className="px-3 py-2">{r.ruleType}</td>
                                    <td className="px-3 py-2">{r.priority}</td>
                                    <td className="px-3 py-2">
                                        <Badge label={r.isActive ? "활성" : "비활성"} variant={r.isActive ? "success" : "default"} />
                                    </td>
                                    <td className="px-3 py-2 text-xs text-gray-500">{r.description || "-"}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </Card>
        </div>
    );
}
