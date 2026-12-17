/**
 * Privacy-safe e-commerce analytics event emitter.
 *
 * Emits structured view_item, select_item, and add_to_cart events containing
 * strictly non-sensitive merchandising metadata (product/SKU IDs, options,
 * currency, unit price, quantity). Never captures PII, tokens, or IP/user IDs.
 */

export type AnalyticsEvent =
  | {
      event: "view_item";
      timestamp: string;
      payload: {
        product_id: string;
        sku_count: number;
      };
    }
  | {
      event: "select_item";
      timestamp: string;
      payload: {
        product_id: string;
        sku_id: string;
        options: Record<string, string>;
        price_cents: number;
        currency: string;
        in_stock: boolean;
      };
    }
  | {
      event: "add_to_cart";
      timestamp: string;
      payload: {
        product_id: string;
        sku_id: string;
        quantity: number;
        unit_price_cents: number;
        currency: string;
      };
    };

export type AnalyticsSink = (event: AnalyticsEvent) => void;

const defaultSink: AnalyticsSink = (evt) => {
  // Dispatch on window CustomEvent so host containers or debug tools can observe
  // without coupling to any third-party vendor script.
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new CustomEvent("pdp:analytics", { detail: evt }));
  }
};

let activeSink: AnalyticsSink = defaultSink;

export function setAnalyticsSink(sink: AnalyticsSink | null): void {
  activeSink = sink ?? defaultSink;
}

export function trackEvent<E extends AnalyticsEvent["event"]>(
  event: E,
  payload: Extract<AnalyticsEvent, { event: E }>["payload"]
): void {
  const record = {
    event,
    timestamp: new Date().toISOString(),
    payload,
  } as AnalyticsEvent;
  activeSink(record);
}
