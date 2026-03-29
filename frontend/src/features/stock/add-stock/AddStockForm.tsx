import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Button from "@/shared/ui/Button";
import { stockApi } from "@/entities/stock/api";

export default function AddStockForm() {
    const [stockCode, setStockCode] = useState("");
    const [stockName, setStockName] = useState("");
    const queryClient = useQueryClient();

    const mutation = useMutation({
        mutationFn: () => stockApi.create({ stockCode, stockName }),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["stocks"] });
            setStockCode("");
            setStockName("");
        },
    });

    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        if (!stockCode || !stockName) return;
        mutation.mutate();
    };

    return (
        <form onSubmit={handleSubmit} className="flex flex-wrap gap-3">
            <input
                value={stockCode}
                onChange={(e) => setStockCode(e.target.value)}
                placeholder="종목코드 (예: 005930)"
                className="bg-midnight border border-border rounded-lg px-3 py-2 text-sm text-text-primary placeholder-text-muted focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent/30 transition-colors font-mono w-48"
            />
            <input
                value={stockName}
                onChange={(e) => setStockName(e.target.value)}
                placeholder="종목명 (예: 삼성전자)"
                className="bg-midnight border border-border rounded-lg px-3 py-2 text-sm text-text-primary placeholder-text-muted focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent/30 transition-colors w-48"
            />
            <Button type="submit" size="sm" disabled={mutation.isPending}>
                {mutation.isPending ? "등록 중..." : "종목 추가"}
            </Button>
        </form>
    );
}
