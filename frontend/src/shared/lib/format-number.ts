export const formatKrw = (amount: number): string =>
    new Intl.NumberFormat("ko-KR", { style: "currency", currency: "KRW" }).format(amount);

export const formatPercent = (value: number, decimals: number = 2): string =>
    (value >= 0 ? "+" : "") + value.toFixed(decimals) + "%";

export const formatQuantity = (value: number): string =>
    new Intl.NumberFormat("ko-KR").format(value);
