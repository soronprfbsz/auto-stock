import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { tradeApi } from "@/entities/trade";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyChip } from "@/shared/ui/StrategyChip";
import { PnlText } from "@/shared/ui/PnlText";

const PAGE_SIZE = 5;

export function TodayByStock() {
    const navigate = useNavigate();
    const [page, setPage] = useState(1);
    const { data, isLoading } = useQuery({
        queryKey: ["tradeStatsByStock", "today"],
        queryFn: () => tradeApi.getStatsByStock({ period: "today" }).then((r) => r.data),
        refetchInterval: 30_000,
    });

    const items = data?.items ?? [];
    const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    const safePage = Math.min(page, totalPages);
    const pageItems = items.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

    return (
        <section className="ui-card">
            <header className="flex items-center justify-between px-5 pt-4.5 pb-3">
                <h2 className="text-[14px] font-bold text-text">오늘 종목별 손익</h2>
                <span className="text-[11px] text-text-3">{items.length}건</span>
            </header>
            {isLoading ? (
                <div className="p-6 flex justify-center"><Spinner /></div>
            ) : !items.length ? (
                <EmptyState message="오늘 거래가 없습니다" />
            ) : (
                <>
                    <ul>
                        {pageItems.map((s) => (
                            <li
                                key={s.stockCode}
                                onClick={() => navigate(`/stocks/${s.stockCode}`)}
                                className="grid grid-cols-[1fr_auto_auto] gap-3 px-5 py-3 border-t border-line cursor-pointer hover:bg-chip"
                            >
                                <div>
                                    <p className="text-[14px] font-bold text-text">{s.stockName}</p>
                                    <p className="text-[11px] text-text-3 num">{s.stockCode}</p>
                                </div>
                                <div className="flex items-center gap-2">
                                    {s.strategyType && <StrategyChip strategyType={s.strategyType} />}
                                    <span className="text-[11px] text-text-3 num">{s.totalTrades}건</span>
                                </div>
                                <div className="text-right self-center">
                                    <PnlText profit={s.totalProfit} rate={s.profitRate} className="text-[13px]" />
                                </div>
                            </li>
                        ))}
                    </ul>
                    {totalPages > 1 && (
                        <div className="flex items-center justify-center gap-4 text-xs text-text-3 px-5 py-3 border-t border-line">
                            <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1} className="px-2 py-1 hover:text-text transition-colors disabled:opacity-30">이전</button>
                            <span className="num text-text-2">{safePage} / {totalPages}</span>
                            <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages} className="px-2 py-1 hover:text-text transition-colors disabled:opacity-30">다음</button>
                        </div>
                    )}
                </>
            )}
        </section>
    );
}
