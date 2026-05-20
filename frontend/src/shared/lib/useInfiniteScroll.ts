import { useEffect, useRef } from "react";

interface Options {
  enabled: boolean;
  onIntersect: () => void;
  rootMargin?: string;
}

/**
 * Attach the returned ref to a sentinel element near the bottom of a list.
 * When it intersects the viewport (and `enabled` is true), `onIntersect` fires.
 */
export function useInfiniteScroll<T extends Element>({
  enabled,
  onIntersect,
  rootMargin = "200px",
}: Options) {
  const ref = useRef<T | null>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node || !enabled) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) onIntersect();
      },
      { rootMargin },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [enabled, onIntersect, rootMargin]);

  return ref;
}
