import type { AddFeedback } from "../types/pdp";

interface FeedbackBannerProps {
  feedback: AddFeedback | null;
}

export function FeedbackBanner({ feedback }: FeedbackBannerProps) {
  if (!feedback) {
    return (
      <div className="sr-only" role="status" aria-live="polite" />
    );
  }

  if (feedback.kind === "success") {
    return (
      <div
        className="feedback-banner feedback-banner--success"
        role="status"
        aria-live="polite"
      >
        <span className="feedback-banner__dot" aria-hidden="true" />
        <span>{feedback.message}</span>
      </div>
    );
  }

  return (
    <div
      className="feedback-banner feedback-banner--error"
      role="alert"
      aria-live="assertive"
    >
      <span className="feedback-banner__dot" aria-hidden="true" />
      <span>{feedback.message}</span>
    </div>
  );
}
