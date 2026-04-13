import { useEffect } from "react";

interface SlideOverProps {
  title: string;
  description?: string;
  onClose: () => void;
  children: React.ReactNode;
  width?: "md" | "lg" | "xl";
}

const WIDTH: Record<NonNullable<SlideOverProps["width"]>, string> = {
  md: "md:max-w-xl",
  lg: "md:max-w-2xl",
  xl: "md:max-w-4xl",
};

export function SlideOver({
  title,
  description,
  onClose,
  children,
  width = "lg",
}: SlideOverProps) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", h);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", h);
      document.body.style.overflow = "";
    };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50">
      <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={onClose} />
      <div className="absolute inset-y-0 right-0 flex w-full justify-end">
        <div
          className={`relative flex h-full w-full max-w-full flex-col rounded-none border-border ui-card shadow-2xl md:border-l ${WIDTH[width]}`}
        >
          <div className="flex items-start justify-between gap-4 border-b border-border px-4 py-4 md:px-6">
            <div className="min-w-0">
              <h2 className="text-sm font-semibold md:text-base">{title}</h2>
              {description && <p className="mt-1 text-xs text-tx-3">{description}</p>}
            </div>
            <button
              onClick={onClose}
              className="flex h-8 w-8 shrink-0 items-center justify-center text-xl text-tx-3 hover:text-tx"
            >
              &times;
            </button>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden px-4 py-4 pb-[max(1rem,env(safe-area-inset-bottom))] md:px-6 md:py-5">
            {children}
          </div>
        </div>
      </div>
    </div>
  );
}

export default SlideOver;
