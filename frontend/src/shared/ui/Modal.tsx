import { useEffect } from "react";

interface ModalProps { title: string; onClose: () => void; children: React.ReactNode; size?: "md" | "lg" | "xl"; }
const w: Record<string, string> = { md: "max-w-md", lg: "max-w-2xl", xl: "max-w-4xl" };

export function Modal({ title, onClose, children, size = "lg" }: ModalProps) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", h);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", h); document.body.style.overflow = ""; };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={onClose} />
      <div className={`relative w-full ${w[size]} v-card border-border-hover animate-enter`}>
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border">
          <h2 className="text-sm font-semibold">{title}</h2>
          <button onClick={onClose} className="text-tx-3 hover:text-tx transition-colors w-6 h-6 flex items-center justify-center rounded hover:bg-surface-2">&#x2715;</button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}
export default Modal;
