interface EmptyStateProps {
  message?: string;
  description?: string;
  icon?: string;
  className?: string;
}

export function EmptyState({
  message = "데이터가 없습니다",
  description,
  icon = "—",
  className = "",
}: EmptyStateProps) {
  return (
    <div className={`flex flex-col items-center justify-center py-10 px-4 text-center ${className}`}>
      <span className="text-2xl mb-2.5 opacity-20 select-none">{icon}</span>
      <p className="text-sm text-text-3 font-medium">{message}</p>
      {description && (
        <p className="text-xs text-text-3 mt-1 opacity-60">{description}</p>
      )}
    </div>
  );
}

export default EmptyState;
