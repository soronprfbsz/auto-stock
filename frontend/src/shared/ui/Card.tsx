interface CardProps {
  title?: string;
  action?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
}

export function Card({ title, action, className = "", children }: CardProps) {
  return (
    <div className={`ui-card ${className}`}>
      {(title || action) && (
        <div className="flex items-center justify-between gap-3 px-4 md:px-5 py-3 border-b border-border">
          {title && <h3 className="text-sm font-semibold text-tx-2">{title}</h3>}
          {action}
        </div>
      )}
      <div className="p-4 md:p-5">{children}</div>
    </div>
  );
}

export default Card;
