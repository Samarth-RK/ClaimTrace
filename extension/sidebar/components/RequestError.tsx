// §FR-35, AC-19, AC-23 — Request-level error with optional Retry control

export function RequestError({
  message,
  retryAfter,
  canRetry,
  onRetry,
}: {
  message: string;
  retryAfter: number | null;
  canRetry: boolean;
  onRetry: () => void;
}) {
  return (
    <div className="ct-request-error" role="alert">
      <p>{message}</p>
      {retryAfter != null && (
        <p>Please wait {retryAfter} seconds before retrying.</p>
      )}
      {canRetry && (
        <button className="ct-retry" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}
