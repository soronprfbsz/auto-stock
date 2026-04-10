import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api/strategyApi";
import type { StrategyConfig } from "@/entities/strategy/model/types";
import { Button } from "@/shared/ui/Button";

interface EditStrategyFormProps {
  config: StrategyConfig;
  onClose: () => void;
}

export function EditStrategyForm({ config, onClose }: EditStrategyFormProps) {
  const [jsonText, setJsonText] = useState(JSON.stringify(config.config, null, 2));
  const [error, setError] = useState("");
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: (newConfig: Record<string, unknown>) =>
      strategyApi.update(config.id, { config: newConfig as StrategyConfig["config"] }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["strategy-configs"] });
      onClose();
    },
  });

  const handleSave = () => {
    try {
      const parsed = JSON.parse(jsonText);
      setError("");
      mutation.mutate(parsed);
    } catch {
      setError("유효한 JSON 형식이 아닙니다.");
    }
  };

  return (
    <div className="space-y-4">
      <h3 className="text-lg font-semibold">{config.displayName} 설정 수정</h3>
      <textarea
        className="w-full h-80 p-3 font-mono text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-gold focus:border-gold"
        value={jsonText}
        onChange={(e) => setJsonText(e.target.value)}
      />
      {error && <p className="text-sm text-red-500">{error}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>취소</Button>
        <Button onClick={handleSave} disabled={mutation.isPending}>
          {mutation.isPending ? "저장 중..." : "저장"}
        </Button>
      </div>
    </div>
  );
}
