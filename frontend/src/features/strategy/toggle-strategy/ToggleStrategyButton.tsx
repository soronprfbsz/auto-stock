import { useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api/strategyApi";
import { Button } from "@/shared/ui/Button";

interface ToggleStrategyButtonProps {
  id: string;
  isActive: boolean;
}

export function ToggleStrategyButton({ id, isActive }: ToggleStrategyButtonProps) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => strategyApi.update(id, { isActive: !isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  return (
    <Button
      variant={isActive ? "danger" : "primary"}
      size="sm"
      onClick={() => mutation.mutate()}
      disabled={mutation.isPending}
    >
      {mutation.isPending ? "변경 중..." : isActive ? "비활성화" : "활성화"}
    </Button>
  );
}
