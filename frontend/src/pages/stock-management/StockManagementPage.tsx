import { useQuery } from "@tanstack/react-query";
import Card from "@/shared/ui/Card";
import Spinner from "@/shared/ui/Spinner";
import Badge from "@/shared/ui/Badge";
import AddStockForm from "@/features/stock/add-stock/AddStockForm";
import RemoveStockButton from "@/features/stock/remove-stock/RemoveStockButton";
import { stockApi } from "@/entities/stock/api";
import { formatDateTime } from "@/shared/lib/format-date";

export function Component() {
    const { data, isLoading } = useQuery({
        queryKey: ["stocks"],
        queryFn: () => stockApi.getList().then((r) => r.data),
    });

    return (
        <div className="space-y-4">
            <h1 className="text-xl font-bold">종목 관리</h1>
            <Card title="종목 추가">
                <AddStockForm />
            </Card>
            <Card title="감시 종목 목록">
                {isLoading ? (
                    <div className="flex justify-center p-4"><Spinner /></div>
                ) : (
                    <table className="w-full text-left text-sm">
                        <thead className="border-b bg-gray-50 text-xs text-gray-500">
                            <tr>
                                <th className="px-3 py-2">종목코드</th>
                                <th className="px-3 py-2">종목명</th>
                                <th className="px-3 py-2">시장</th>
                                <th className="px-3 py-2">상태</th>
                                <th className="px-3 py-2">등록일</th>
                                <th className="px-3 py-2"></th>
                            </tr>
                        </thead>
                        <tbody>
                            {data?.items.map((s) => (
                                <tr key={s.id} className="border-b hover:bg-gray-50">
                                    <td className="px-3 py-2 font-mono">{s.stockCode}</td>
                                    <td className="px-3 py-2 font-medium">{s.stockName}</td>
                                    <td className="px-3 py-2">{s.market.toUpperCase()}</td>
                                    <td className="px-3 py-2">
                                        <Badge label={s.isActive ? "활성" : "비활성"} variant={s.isActive ? "success" : "default"} />
                                    </td>
                                    <td className="px-3 py-2 text-xs text-gray-500">{formatDateTime(s.createdAt)}</td>
                                    <td className="px-3 py-2"><RemoveStockButton stockCode={s.stockCode} /></td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </Card>
        </div>
    );
}
