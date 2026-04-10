import { useState, useEffect, useRef } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Search, Loader2 } from "lucide-react";
import { stockApi } from "@/entities/stock/api/stockApi";
import type { ApiError } from "@/shared/api/client";

interface SearchResult {
  stockCode: string;
  stockName: string;
  market: string;
}

export default function AddStockForm() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [showDropdown, setShowDropdown] = useState(false);
  const [isSearching, setIsSearching] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const wrapperRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();

  const addMutation = useMutation({
    mutationFn: (item: { stockCode: string; stockName: string; market?: string }) =>
      stockApi.create({ stockCode: item.stockCode, stockName: item.stockName, market: item.market }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["stocks"] });
      setQuery("");
      setResults([]);
      setShowDropdown(false);
      setErrorMsg("");
    },
    onError: (err) => {
      const apiErr = err as unknown as ApiError;
      setErrorMsg(apiErr.error?.message ?? "등록 중 오류가 발생했습니다.");
    },
  });

  useEffect(() => {
    if (query.length < 2) {
      setShowDropdown(false);
      setResults([]);
      return;
    }
    const timer = setTimeout(async () => {
      setIsSearching(true);
      try {
        const { data } = await stockApi.search(query);
        setResults(data.items.slice(0, 10));
        setShowDropdown(true);
      } catch {
        setResults([]);
      } finally {
        setIsSearching(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setShowDropdown(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") setShowDropdown(false);
  };

  const handleSelect = (item: SearchResult) => {
    addMutation.reset();
    setErrorMsg("");
    addMutation.mutate({ stockCode: item.stockCode, stockName: item.stockName, market: item.market || undefined });
  };

  return (
    <div ref={wrapperRef} className="relative">
      {/* 검색 input — flex wrapper 패턴 */}
      <div
        className="flex items-center gap-2.5 w-full bg-bg border border-border rounded-lg px-3.5 py-2 transition-colors focus-within:border-gold"
        onClick={() => inputRef.current?.focus()}
      >
        <span className="shrink-0 text-tx-3">
          {isSearching || addMutation.isPending ? (
            <Loader2 size={16} className="animate-spin text-gold" />
          ) : (
            <Search size={16} />
          )}
        </span>
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => { setQuery(e.target.value); setErrorMsg(""); addMutation.reset(); }}
          onKeyDown={handleKeyDown}
          placeholder="종목명 검색 (예: 삼성전자, SK하이닉스)"
          className="flex-1 bg-transparent text-sm text-tx outline-none placeholder:text-tx-3"
          disabled={addMutation.isPending}
        />
      </div>

      {showDropdown && (
        <div className="absolute z-50 mt-1 w-full bg-card border border-border rounded-lg shadow-lg max-h-60 overflow-y-auto">
          {results.length === 0 ? (
            <div className="px-3 py-4 text-center text-xs text-tx-3">
              검색 결과가 없습니다
            </div>
          ) : (
            <ul>
              {results.map((item) => (
                <li
                  key={item.stockCode}
                  onClick={() => handleSelect(item)}
                  className="flex items-center justify-between px-3 py-2 cursor-pointer hover:bg-elevated transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-sm text-tx">{item.stockName}</span>
                    {item.market && <span className="text-[10px] text-tx-3 uppercase">{item.market}</span>}
                  </div>
                  <span className="num text-xs text-tx-3">{item.stockCode}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {errorMsg && (
        <p className="mt-1.5 text-xs text-red">{errorMsg}</p>
      )}
    </div>
  );
}
