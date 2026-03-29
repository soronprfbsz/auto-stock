import { useMutation } from "@tanstack/react-query";
import { Button } from "@/shared/ui/Button";
import { apiClient } from "@/shared/api/client";

export default function StopEngineButton() {
  const mutation = useMutation({
    mutationFn: () => apiClient.post("/systems/engine/stop"),
  });

  return (
    <Button
      variant="danger"
      size="sm"
      onClick={() => mutation.mutate()}
      disabled={mutation.isPending}
    >
      엔진 중지
    </Button>
  );
}
