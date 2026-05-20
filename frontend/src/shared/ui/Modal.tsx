import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";

interface ModalProps {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  size?: "md" | "lg" | "xl";
}

const sz: Record<string, string> = {
  md: "w-[calc(100vw-2rem)] sm:max-w-md md:max-w-lg",
  lg: "w-[calc(100vw-2rem)] sm:max-w-lg md:max-w-2xl",
  xl: "w-[calc(100vw-2rem)] sm:max-w-xl md:max-w-2xl xl:max-w-4xl",
};

export function Modal({ title, onClose, children, size = "lg" }: ModalProps) {
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="modal-overlay fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
        <Dialog.Content
          className={`modal-content fixed left-1/2 top-1/2 z-50 -translate-x-1/2 -translate-y-1/2 ${sz[size]} ui-card max-h-[90vh] flex flex-col shadow-2xl rounded-xl`}
          onCloseAutoFocus={(e) => e.preventDefault()}
        >
          <div className="flex items-center justify-between px-4 md:px-6 py-3 md:py-4 border-b border-line shrink-0">
            <Dialog.Title className="font-semibold text-sm md:text-base">{title}</Dialog.Title>
            <Dialog.Close className="text-text-3 hover:text-text text-xl w-8 h-8 flex items-center justify-center">
              <X size={18} />
            </Dialog.Close>
          </div>
          <div className="p-4 md:p-6 overflow-y-auto">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export default Modal;
