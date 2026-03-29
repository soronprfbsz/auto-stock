import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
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
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">종목 관리</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">감시 종목 추가 및 관리</p>
      </div>

      <div className="ui-card animate-in delay-1 overflow-visible relative z-20">
        <div className="px-4 md:px-5 py-3 border-b border-border">
          <span className="text-sm font-semibold text-tx-2">종목 추가</span>
        </div>
        <div className="p-4 md:p-5 overflow-visible">
          <AddStockForm />
        </div>
      </div>

      <div className="ui-card animate-in delay-2">
        <div className="px-4 md:px-5 py-3 border-b border-border">
          <span className="text-sm font-semibold text-tx-2">감시 종목 목록</span>
        </div>
        {isLoading ? (
          <Spinner />
        ) : !data?.items?.length ? (
          <EmptyState icon="🔍" message="감시 종목이 없습니다" description="위에서 종목코드를 입력하여 추가하세요" />
        ) : (
          <div className="overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>종목코드</th>
                  <th>종목명</th>
                  <th className="hidden md:table-cell">시장</th>
                  <th>상태</th>
                  <th className="hidden md:table-cell">등록일</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((s) => (
                  <tr key={s.id}>
                    <td className="num text-gold text-sm">
                      <Link to={`/stocks/${s.stockCode}`} className="hover:underline">{s.stockCode}</Link>
                    </td>
                    <td className="font-medium">
                      <Link to={`/stocks/${s.stockCode}`} className="hover:text-gold transition-colors">{s.stockName}</Link>
                    </td>
                    <td className="num text-tx-3 text-xs hidden md:table-cell">{s.market.toUpperCase()}</td>
                    <td>
                      <Badge variant={s.isActive ? "success" : "default"}>
                        {s.isActive ? "활성" : "비활성"}
                      </Badge>
                    </td>
                    <td className="num text-tx-3 text-xs hidden md:table-cell">{formatDateTime(s.createdAt)}</td>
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
