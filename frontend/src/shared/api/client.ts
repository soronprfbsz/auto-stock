import axios from "axios";
import { API_BASE_URL } from "@/shared/config/constants";

export interface PaginatedResponse<T> {
    items: T[];
    pagination: {
        page: number;
        perPage: number;
        totalCount: number;
        totalPages: number;
    };
}

export interface ListResponse<T> {
    items: T[];
}

export interface ApiError {
    error: {
        code: string;
        message: string;
        details: unknown | null;
    };
}

export const apiClient = axios.create({
    baseURL: API_BASE_URL,
    headers: { "Content-Type": "application/json" },
});

apiClient.interceptors.response.use(
    (response) => response,
    (error) => {
        const apiError = error.response?.data as ApiError | undefined;
        return Promise.reject(apiError ?? error);
    }
);
