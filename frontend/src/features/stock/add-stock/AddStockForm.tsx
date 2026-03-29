import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Button from "@/shared/ui/Button";
import { stockApi } from "@/entities/stock/api";
import type { ApiError } from "@/shared/api/client";

export default function AddStockForm() {
  const [stockCode, setStockCode] = useState("");
  const [stockName, setStockName] = useState("");
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: () => stockApi.create({ stockCode: stockCode.trim(), stockName: stockName.trim() }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["stocks"] });
      setStockCode("");
      setStockName("");
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    mutation.reset();
    if (!stockCode.trim() || !stockName.trim()) return;
    mutation.mutate();
  };

  const handleClick = () => {
    if (!stockCode.trim() || !stockName.trim()) return;
    mutation.mutate();
  };

  const errorMsg = mutation.error
    ? ((mutation.error as unknown as ApiError).error?.message ?? "등록 중 오류가 발생했습니다.")
    : null;

  return (
    <div className="space-y-3">
      <form onSubmit={handleSubmit} className="flex flex-wrap gap-3">
        <input
          value={stockCode}
          onChange={(e) => setStockCode(e.target.value)}
          placeholder="종목코드 (예: 005930)"
          className="ui-input num w-full sm:w-48"
        />
        <input
          value={stockName}
          onChange={(e) => setStockName(e.target.value)}
          placeholder="종목명 (예: 삼성전자)"
          className="ui-input w-full sm:w-48"
        />
        <Button type="button" size="sm" disabled={mutation.isPending} onClick={handleClick}>
          {mutation.isPending ? "등록 중..." : "종목 추가"}
        </Button>
      </form>
      {errorMsg && <p className="text-xs text-red">{errorMsg}</p>}
    </div>
  );
}
