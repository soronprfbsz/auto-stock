import { useEffect, useRef, useCallback } from "react";
import { WS_BASE_URL } from "@/shared/config/constants";

export default function useWebSocket<T>(path: string, onMessage: (data: T) => void) {
    const wsRef = useRef<WebSocket | null>(null);
    const reconnectTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

    const connect = useCallback(() => {
        const url = WS_BASE_URL + "/" + path;
        const ws = new WebSocket(url);

        ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data) as T;
                onMessage(data);
            } catch { /* 파싱 실패 무시 */ }
        };

        ws.onclose = () => {
            reconnectTimer.current = setTimeout(connect, 3000);
        };

        wsRef.current = ws;
    }, [path, onMessage]);

    useEffect(() => {
        connect();
        return () => {
            clearTimeout(reconnectTimer.current);
            wsRef.current?.close();
        };
    }, [connect]);
}
