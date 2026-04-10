import { useMutation, useQueryClient } from "@tanstack/react-query";
import Button from "@/shared/ui/Button";
import { stockApi } from "@/entities/stock/api/stockApi";

interface Props { stockCode: string; }

export default function RemoveStockButton({ stockCode }: Props) {
    const queryClient = useQueryClient();

    const mutation = useMutation({
        mutationFn: () => stockApi.remove(stockCode),
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ["stocks"] }),
    });

    return (
        <Button variant="danger" size="sm" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
            삭제
        </Button>
    );
}
