export const formatKrw = (amount: number): string =>
    new Intl.NumberFormat("ko-KR", { style: "currency", currency: "KRW" }).format(amount);

/** 부호 포함 금액: +₩1,000 / -₩500 */
export const formatSignedKrw = (amount: number): string =>
    `${amount >= 0 ? "+" : "-"}${formatKrw(Math.abs(amount))}`;

/** 퍼센트 포맷. signed=true(기본)이면 양수에 +를 붙임: +0.50% / -1.20%. signed=false면 부호 없음. */
export const formatPercent = (value: number, decimals: number = 2, signed: boolean = true): string =>
    (signed && value >= 0 ? "+" : "") + value.toFixed(decimals) + "%";

/** 부호 포함 금액+비율: +₩1,000(+0.50%) / -₩500(-1.20%) */
export const formatSignedKrwWithRate = (amount: number, rate?: number | null, decimals: number = 2): string => {
    const amountText = formatSignedKrw(amount);
    if (rate == null || Number.isNaN(Number(rate))) return amountText;
    return `${amountText}(${formatPercent(Number(rate), decimals)})`;
};

export const formatQuantity = (value: number): string =>
    new Intl.NumberFormat("ko-KR").format(value);
