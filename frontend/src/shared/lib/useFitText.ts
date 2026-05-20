import { useLayoutEffect, useRef } from "react";

/**
 * 자식 텍스트가 부모 컨테이너 폭을 초과하지 않도록 폰트 사이즈를
 * 단계적으로 축소한다. 부모 크기 변화에도 ResizeObserver로 자동 반응.
 *
 * @param deps 텍스트나 의존 값 — 변경 시 재측정
 * @param options.max 시작/최대 폰트 사이즈 (px). 미지정 시 element의 computed font-size 사용
 * @param options.min 최소 폰트 사이즈 (px). 기본 12
 */
export function useFitText<T extends HTMLElement = HTMLDivElement>(
    deps: unknown[],
    options?: { max?: number; min?: number },
) {
    const ref = useRef<T>(null);
    const min = options?.min ?? 12;
    const explicitMax = options?.max;

    // eslint-disable-next-line react-hooks/exhaustive-deps
    useLayoutEffect(() => {
        const el = ref.current;
        const parent = el?.parentElement;
        if (!el || !parent) return;

        const startSize = explicitMax ?? parseFloat(getComputedStyle(el).fontSize);

        const fit = () => {
            el.style.fontSize = `${startSize}px`;
            let fontSize = startSize;
            while (el.scrollWidth > parent.clientWidth && fontSize > min) {
                fontSize -= 1;
                el.style.fontSize = `${fontSize}px`;
            }
        };

        fit();
        const ro = new ResizeObserver(fit);
        ro.observe(parent);
        return () => ro.disconnect();
    }, deps);

    return ref;
}
