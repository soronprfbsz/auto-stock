import { useMutation } from "@tanstack/react-query";
import { Button } from "@/shared/ui/Button";
import { apiClient } from "@/shared/api/client";

export default function StartEngineButton() {
  const mutation = useMutation({
    mutationFn: () => apiClient.post("/systems/engine/start"),
  });

  return (
    <Button
      variant="primary"
      size="sm"
      onClick={() => mutation.mutate()}
      disabled={mutation.isPending}
    >
      엔진 시작
    </Button>
  );
}
