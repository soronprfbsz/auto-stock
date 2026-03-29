import { useQuery } from "@tanstack/react-query";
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
    <div className="space-y-5">
      <div className="animate-enter">
        <h1 className="text-lg font-semibold text-tx">종목 관리</h1>
      </div>

      <div className="v-card animate-enter delay-1">
        <div className="px-4 py-3 border-b border-white/[0.06]">
          <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3">종목 추가</span>
        </div>
        <div className="p-4">
          <AddStockForm />
        </div>
      </div>

      <div className="v-card animate-enter delay-2">
        <div className="px-4 py-3 border-b border-white/[0.06]">
          <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3">감시 종목 목록</span>
        </div>
        {isLoading ? (
          <div className="flex justify-center p-12">
            <Spinner />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="v-table">
              <thead>
                <tr>
                  <th>종목코드</th>
                  <th>종목명</th>
                  <th>시장</th>
                  <th>상태</th>
                  <th>등록일</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {data?.items.map((s) => (
                  <tr key={s.id}>
                    <td className="num text-blue text-sm">{s.stockCode}</td>
                    <td className="font-medium text-tx">{s.stockName}</td>
                    <td className="num text-tx-3 text-xs">{s.market.toUpperCase()}</td>
                    <td>
                      <Badge
                        label={s.isActive ? "활성" : "비활성"}
                        variant={s.isActive ? "success" : "default"}
                      />
                    </td>
                    <td className="num text-tx-3 text-xs">{formatDateTime(s.createdAt)}</td>
                    <td>
                      <RemoveStockButton stockCode={s.stockCode} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
