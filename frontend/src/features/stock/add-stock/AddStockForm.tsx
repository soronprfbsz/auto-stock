import { useState, useCallback } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Search, Loader2 } from "lucide-react";
import { Button } from "@/shared/ui/Button";
import { stockApi } from "@/entities/stock/api";
import type { ApiError } from "@/shared/api/client";

export default function AddStockForm() {
  const [stockCode, setStockCode] = useState("");
  const [stockName, setStockName] = useState("");
  const [validationMsg, setValidationMsg] = useState("");
  const [isLookingUp, setIsLookingUp] = useState(false);
  const [autoFilled, setAutoFilled] = useState(false);
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: () => stockApi.create({ stockCode: stockCode.trim(), stockName: stockName.trim() }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["stocks"] });
      setStockCode("");
      setStockName("");
      setValidationMsg("");
      setAutoFilled(false);
    },
  });

  const lookupStockName = useCallback(async (code: string) => {
    const trimmed = code.trim();
    if (trimmed.length < 6) return;

    setIsLookingUp(true);
    setValidationMsg("");
    try {
      const { data } = await stockApi.getPrice(trimmed);
      if (data.stockName) {
        setStockName(data.stockName);
        setAutoFilled(true);
      } else {
        setValidationMsg("종목명을 자동으로 찾을 수 없습니다. 직접 입력해주세요.");
        setAutoFilled(false);
      }
    } catch {
      setValidationMsg("종목코드를 확인해주세요. 조회에 실패했습니다.");
      setAutoFilled(false);
    } finally {
      setIsLookingUp(false);
    }
  }, []);

  const handleCodeChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value;
    setStockCode(val);
    setValidationMsg("");
    setAutoFilled(false);
    setStockName("");

    // 6자리 완성 시 자동 조회
    if (val.trim().length === 6 && /^\d{6}$/.test(val.trim())) {
      lookupStockName(val);
    }
  };

  const handleCodeBlur = () => {
    const trimmed = stockCode.trim();
    if (trimmed.length >= 6 && !stockName && !isLookingUp) {
      lookupStockName(trimmed);
    }
  };

  const handleClick = () => {
    mutation.reset();
    setValidationMsg("");

    const code = stockCode.trim();
    const name = stockName.trim();

    if (!code) {
      setValidationMsg("종목코드를 입력해주세요. (예: 005930)");
      return;
    }
    if (!name && !isLookingUp) {
      setValidationMsg("종목명을 조회 중이거나 입력이 필요합니다.");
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
      <div className="flex flex-wrap gap-3 items-center">
        <div className="relative w-full sm:w-48">
          <input
            value={stockCode}
            onChange={handleCodeChange}
            onBlur={handleCodeBlur}
            placeholder="종목코드 (예: 005930)"
            className="ui-input num w-full pr-8"
            maxLength={6}
          />
          <div className="absolute right-2.5 top-1/2 -translate-y-1/2 text-tx-3">
            {isLookingUp ? (
              <Loader2 size={14} className="animate-spin text-gold" />
            ) : (
              <Search size={14} />
            )}
          </div>
        </div>
        <input
          value={stockName}
          onChange={(e) => { setStockName(e.target.value); setValidationMsg(""); setAutoFilled(false); }}
          placeholder={isLookingUp ? "조회 중..." : "종목명 (자동입력)"}
          className={`ui-input w-full sm:w-48 ${autoFilled ? "text-gold" : ""}`}
          readOnly={isLookingUp}
        />
        <Button type="button" size="sm" disabled={mutation.isPending || isLookingUp} onClick={handleClick}>
          {mutation.isPending ? "등록 중..." : "종목 추가"}
        </Button>
      </div>
      {msg && <p className={`text-xs ${errorMsg ? "text-red" : "text-amber"}`}>{msg}</p>}
    </div>
  );
}
