export const formatKrw = (amount: number): string =>
    new Intl.NumberFormat("ko-KR", { style: "currency", currency: "KRW" }).format(amount);

export const formatPercent = (value: number, decimals: number = 2): string =>
    (value >= 0 ? "+" : "") + value.toFixed(decimals) + "%";

export const formatSignedKrwWithRate = (amount: number, rate?: number | null, decimals: number = 2): string => {
    const amountText = `${amount >= 0 ? "+" : "-"}${formatKrw(Math.abs(amount))}`;
    if (rate == null || Number.isNaN(Number(rate))) return amountText;
    return `${amountText}(${Math.abs(Number(rate)).toFixed(decimals)}%)`;
};

export const formatQuantity = (value: number): string =>
    new Intl.NumberFormat("ko-KR").format(value);
