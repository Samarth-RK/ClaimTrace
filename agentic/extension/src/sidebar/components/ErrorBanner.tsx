// DESIGN §17.3 — request-level error with optional single Retry; 429 shows retry_after.
import { retryAfterText } from "../resultState";

export function ErrorBanner({
  title = "Verification failed",
  message,
  retryAfter,
  canRetry,
  onRetry,
}: {
  title?: string;
  message: string;
  retryAfter: number | null;
  canRetry: boolean;
  onRetry: () => void;
}) {
  const wait = retryAfterText(retryAfter);
  return (
    <div className="ct-error" role="alert">
      <div className="ct-error-title">{title}</div>
      <p className="ct-error-msg">{message}</p>
      {wait && <p className="ct-error-wait">{wait}</p>}
      {canRetry && (
        <button type="button" className="ct-btn ct-btn-primary" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}
