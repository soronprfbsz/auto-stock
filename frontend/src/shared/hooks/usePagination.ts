import { useState, useCallback } from "react";
import { DEFAULT_PAGE_SIZE } from "@/shared/config/constants";

export default function usePagination(initialPerPage: number = DEFAULT_PAGE_SIZE) {
    const [page, setPage] = useState(1);
    const [perPage] = useState(initialPerPage);

    const handleNextPage = useCallback(() => setPage((p) => p + 1), []);
    const handlePrevPage = useCallback(() => setPage((p) => Math.max(1, p - 1)), []);
    const handleGoToPage = useCallback((target: number) => setPage(target), []);

    return { page, perPage, handleNextPage, handlePrevPage, handleGoToPage };
}
