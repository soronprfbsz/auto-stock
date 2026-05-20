import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";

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

export function SlideOver({ title, description, onClose, children, width = "lg" }: SlideOverProps) {
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="sheet-overlay fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
        <Dialog.Content
          className={`sheet-panel fixed inset-y-0 right-0 z-50 flex w-full flex-col ui-card rounded-none shadow-2xl md:border-l md:border-line ${WIDTH[width]}`}
          onCloseAutoFocus={(e) => e.preventDefault()}
        >
          <div className="flex items-start justify-between gap-4 border-b border-line px-4 py-4 md:px-6">
            <div className="min-w-0">
              <Dialog.Title className="text-sm font-semibold md:text-base">{title}</Dialog.Title>
              {description && (
                <Dialog.Description className="mt-1 text-xs text-text-3">{description}</Dialog.Description>
              )}
            </div>
            <Dialog.Close className="flex h-8 w-8 shrink-0 items-center justify-center text-text-3 hover:text-text">
              <X size={18} />
            </Dialog.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden px-4 py-4 pb-[max(1rem,env(safe-area-inset-bottom))] md:px-6 md:py-5">
            {children}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export default SlideOver;
