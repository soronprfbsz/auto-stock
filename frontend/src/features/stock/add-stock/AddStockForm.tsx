import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/shared/ui/Button";
import { stockApi } from "@/entities/stock/api";
import type { ApiError } from "@/shared/api/client";

export default function AddStockForm() {
  const [stockCode, setStockCode] = useState("");
  const [stockName, setStockName] = useState("");
  const [validationMsg, setValidationMsg] = useState("");
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: () => stockApi.create({ stockCode: stockCode.trim(), stockName: stockName.trim() }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["stocks"] });
      setStockCode("");
      setStockName("");
      setValidationMsg("");
    },
  });

  const handleClick = () => {
    mutation.reset();
    setValidationMsg("");

    const code = stockCode.trim();
    const name = stockName.trim();

    if (!code && !name) {
      setValidationMsg("종목코드와 종목명을 모두 입력해주세요.");
      return;
    }
    if (!code) {
      setValidationMsg("종목코드를 입력해주세요. (예: 005930)");
      return;
    }
    if (!name) {
      setValidationMsg("종목명을 입력해주세요. (예: 삼성전자)");
      return;
    }

    mutation.mutate();
  };

  const errorMsg = mutation.error
    ? ((mutation.error as unknown as ApiError).error?.message ?? "등록 중 오류가 발생했습니다.")
    : null;

  const msg = errorMsg || validationMsg;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-3">
        <input
          value={stockCode}
          onChange={(e) => { setStockCode(e.target.value); setValidationMsg(""); }}
          placeholder="종목코드 (예: 005930)"
          className="ui-input num w-full sm:w-48"
        />
        <input
          value={stockName}
          onChange={(e) => { setStockName(e.target.value); setValidationMsg(""); }}
          placeholder="종목명 (예: 삼성전자)"
          className="ui-input w-full sm:w-48"
        />
        <Button type="button" size="sm" disabled={mutation.isPending} onClick={handleClick}>
          {mutation.isPending ? "등록 중..." : "종목 추가"}
        </Button>
      </div>
      {msg && <p className={`text-xs ${errorMsg ? "text-red" : "text-amber"}`}>{msg}</p>}
    </div>
  );
}
