import { describeError } from "../api/client";
import { Button } from "./Button";

type Props = { error: unknown; onRetry?: () => void; retryTestId?: string; testId?: string };

/** The API's message and hint, with a way to retry. No raw codes, no stack traces. */
export function ErrorNote({ error, onRetry, retryTestId = "retry", testId = "error-note" }: Props) {
  const { message, hint } = describeError(error);
  return (
    <div role="alert" data-testid={testId} className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
      <p className="font-medium">{message}</p>
      {hint ? <p className="mt-1 text-rose-800">{hint}</p> : null}
      {onRetry ? (
        <Button variant="secondary" size="sm" className="mt-2" onClick={onRetry} data-testid={retryTestId}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}
