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
            // 부모의 content area = clientWidth - paddingX (padding 영역은 자식이 침범 불가)
            const parentStyle = getComputedStyle(parent);
            const paddingX =
                (parseFloat(parentStyle.paddingLeft) || 0) +
                (parseFloat(parentStyle.paddingRight) || 0);
            const maxWidth = parent.clientWidth - paddingX;
            if (maxWidth <= 0) return;

            el.style.fontSize = `${startSize}px`;
            let fontSize = startSize;
            while (el.scrollWidth > maxWidth && fontSize > min) {
                fontSize -= 1;
                el.style.fontSize = `${fontSize}px`;
            }
        };

        // 마운트 직후엔 폰트/스타일 로딩 타이밍 영향이 있을 수 있어 한 프레임 뒤 한 번 더
        fit();
        const raf = requestAnimationFrame(fit);
        const ro = new ResizeObserver(fit);
        ro.observe(parent);
        return () => {
            cancelAnimationFrame(raf);
            ro.disconnect();
        };
    }, deps);

    return ref;
}
