import { useEffect } from "react";

interface ModalProps {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  size?: "md" | "lg" | "xl";
}

const sz: Record<string, string> = {
  md: "max-w-[calc(100vw-2rem)] sm:max-w-md md:max-w-lg",
  lg: "max-w-[calc(100vw-2rem)] sm:max-w-lg md:max-w-2xl",
  xl: "max-w-[calc(100vw-2rem)] sm:max-w-xl md:max-w-2xl xl:max-w-4xl",
};

export function Modal({ title, onClose, children, size = "lg" }: ModalProps) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", h);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", h); document.body.style.overflow = ""; };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-0 sm:p-4">
      <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={onClose} />
      <div className={`relative w-full ${sz[size]} ui-card animate-in rounded-t-2xl sm:rounded-xl max-h-[90vh] flex flex-col`}>
        <div className="flex items-center justify-between px-4 md:px-6 py-3 md:py-4 border-b border-border shrink-0">
          <h2 className="font-semibold text-sm md:text-base">{title}</h2>
          <button onClick={onClose} className="text-tx-3 hover:text-tx text-xl w-8 h-8 flex items-center justify-center">&times;</button>
        </div>
        <div className="p-4 md:p-6 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
}

export default Modal;
