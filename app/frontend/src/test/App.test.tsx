import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { setAnalyticsSink, type AnalyticsEvent } from "../domain/analytics";
import type { AddToCartResponse, Cart, Product } from "../types/pdp";

function makeProduct(): Product {
  return {
    id: "merino-overshirt",
    name: "Merino Field Overshirt",
    subtitle: "320gsm Australian Merino Wool",
    description: "Structured heavyweight overshirt.",
    default_image_url: "/api/assets/default.svg",
    options: [
      { name: "colour", label: "Colour", values: ["Obsidian", "Sage", "Sand"] },
      { name: "size", label: "Size", values: ["S", "M", "L"] },
    ],
    skus: [
      {
        id: "SKU-OBS-S",
        price_cents: 18900,
        currency: "AUD",
        available_quantity: 4,
        image_url: "/api/assets/SKU-OBS-S.svg",
        options: { colour: "Obsidian", size: "S" },
      },
      {
        id: "SKU-OBS-M",
        price_cents: 18900,
        currency: "AUD",
        available_quantity: 1,
        image_url: "/api/assets/SKU-OBS-M.svg",
        options: { colour: "Obsidian", size: "M" },
      },
      {
        id: "SKU-OBS-L",
        price_cents: 19900,
        currency: "AUD",
        available_quantity: 0,
        image_url: "/api/assets/SKU-OBS-L.svg",
        options: { colour: "Obsidian", size: "L" },
      },
      {
        id: "SKU-SAG-S",
        price_cents: 19500,
        currency: "AUD",
        available_quantity: 3,
        image_url: "/api/assets/SKU-SAG-S.svg",
        options: { colour: "Sage", size: "S" },
      },
      {
        id: "SKU-SND-S",
        price_cents: 18500,
        currency: "AUD",
        available_quantity: 6,
        image_url: "/api/assets/SKU-SND-S.svg",
        options: { colour: "Sand", size: "S" },
      },
      {
        id: "SKU-SND-M",
        price_cents: 18500,
        currency: "AUD",
        available_quantity: 2,
        image_url: "/api/assets/SKU-SND-M.svg",
        options: { colour: "Sand", size: "M" },
      },
    ],
  };
}

const EMPTY_CART: Cart = {
  items: [],
  total_item_count: 0,
  subtotal_cents: 0,
  currency: "AUD",
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAnalyticsSink(null);
});

describe("Variant PDP App", () => {
  it("handles initial load failure and recovers via Retry without full page reload", async () => {
    const user = userEvent.setup();
    let productCalls = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/products/")) {
          productCalls += 1;
          if (productCalls === 1) {
            return jsonResponse(
              { error: { code: "INTERNAL_SERVER_ERROR", message: "Temporary outage" } },
              500
            );
          }
          return jsonResponse(makeProduct());
        }
        return jsonResponse(EMPTY_CART);
      })
    );

    render(<App />);

    expect(await screen.findByTestId("load-error-state")).toBeInTheDocument();
    expect(screen.getByText(/Temporary outage/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("heading", { name: "Merino Field Overshirt" })).toBeInTheDocument();
    expect(screen.getByTestId("selected-sku")).toHaveTextContent("SKU: SKU-OBS-S");
    expect(screen.getByTestId("cart-count")).toHaveTextContent("0");
  });

  it("updates variant state, clamps quantity, disables unavailable combinations, and shows invalid/OOS/incomplete states", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/products/")) return jsonResponse(makeProduct());
        return jsonResponse(EMPTY_CART);
      })
    );

    render(<App />);
    await screen.findByRole("heading", { name: "Merino Field Overshirt" });

    // Increase quantity to 4 on Obsidian / S (4 available)
    const incBtn = screen.getByRole("button", { name: "Increase quantity" });
    await user.click(incBtn);
    await user.click(incBtn);
    await user.click(incBtn);
    expect(screen.getByLabelText("Quantity")).toHaveValue(4);

    // Switch to Obsidian / M (only 1 available) -> quantity must clamp down to 1
    await user.click(screen.getByRole("button", { name: /^Size M/ }));
    expect(screen.getByTestId("selected-sku")).toHaveTextContent("SKU: SKU-OBS-M");
    expect(screen.getByLabelText("Quantity")).toHaveValue(1);
    expect(screen.getByTestId("stock-status")).toHaveTextContent(/Only 1 left/i);

    // Switch to Obsidian / L (out of stock) -> Out of stock & CTA disabled
    await user.click(screen.getByRole("button", { name: /^Size L/ }));
    expect(screen.getByTestId("stock-status")).toHaveTextContent(/Out of stock/i);
    expect(screen.getByRole("button", { name: "Out of stock" })).toBeDisabled();

    // Switch Colour to Sand while L is selected -> Invalid combination (Sand / L)
    await user.click(screen.getByRole("button", { name: /^Colour Sand/ }));
    expect(screen.getByTestId("stock-status")).toHaveTextContent(/Sand \/ L is not available/i);
    expect(screen.getByRole("button", { name: "Combination unavailable" })).toBeDisabled();

    // Pick Size S -> resolves SKU-SND-S and explicitly disables Size L
    await user.click(screen.getByRole("button", { name: /^Size S/ }));
    expect(screen.getByTestId("selected-sku")).toHaveTextContent("SKU: SKU-SND-S");
    expect(screen.getByTestId("product-hero-image")).toHaveAttribute(
      "src",
      "/api/assets/SKU-SND-S.svg"
    );
    expect(screen.getByRole("button", { name: /^Size L/ })).toBeDisabled();

    // Clear selection -> Incomplete state with price range
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.getByTestId("stock-status")).toHaveTextContent(/Select colour and size/i);
    expect(screen.getByRole("button", { name: /Select colour & size/i })).toBeDisabled();
  });

  it("prevents duplicate submissions on rapid clicks, shows progress, and updates cart + stock", async () => {
    const user = userEvent.setup();
    let resolveAdd!: (res: Response) => void;
    const addCalls: Array<{ key: string | null; body: string }> = [];

    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/api/products/")) return Promise.resolve(jsonResponse(makeProduct()));
        if (url.endsWith("/api/cart") && (!init?.method || init.method === "GET")) {
          return Promise.resolve(jsonResponse(EMPTY_CART));
        }
        const headers = new Headers(init?.headers);
        addCalls.push({
          key: headers.get("Idempotency-Key"),
          body: String(init?.body ?? ""),
        });
        return new Promise<Response>((resolve) => {
          resolveAdd = resolve;
        });
      })
    );

    render(<App />);
    await screen.findByRole("heading", { name: "Merino Field Overshirt" });

    const cta = screen.getByRole("button", { name: "Add to cart" });
    // Fire multiple rapid clicks while request is in flight
    await user.click(cta);
    await user.click(cta);
    await user.click(cta);

    expect(addCalls).toHaveLength(1);
    expect(addCalls[0]?.key).toBeTruthy();
    expect(screen.getByRole("button", { name: /Adding to cart/i })).toBeDisabled();
    // Optimistic cart increment shown immediately while pending
    expect(screen.getByTestId("cart-count")).toHaveTextContent("1");

    const serverResp: AddToCartResponse = {
      cart: {
        items: [
          {
            sku_id: "SKU-OBS-S",
            product_id: "merino-overshirt",
            product_name: "Merino Field Overshirt",
            options: { colour: "Obsidian", size: "S" },
            unit_price_cents: 18900,
            currency: "AUD",
            quantity: 1,
            line_total_cents: 18900,
            image_url: "/api/assets/SKU-OBS-S.svg",
          },
        ],
        total_item_count: 1,
        subtotal_cents: 18900,
        currency: "AUD",
      },
      added_sku_id: "SKU-OBS-S",
      added_quantity: 1,
      sku_available_quantity: 3,
      idempotent_replay: false,
    };
    resolveAdd(jsonResponse(serverResp));

    expect(await screen.findByRole("status")).toHaveTextContent(/Added 1 × Merino Field Overshirt/i);
    expect(screen.getByTestId("cart-count")).toHaveTextContent("1");
    expect(screen.getByTestId("stock-status")).toHaveTextContent(/3 available/i);
  });

  it("rolls back optimistic cart count and reconciles fresher stock on 409 INSUFFICIENT_STOCK", async () => {
    const user = userEvent.setup();
    const updatedProduct = makeProduct();
    const skuObsS = updatedProduct.skus.find((s) => s.id === "SKU-OBS-S");
    if (skuObsS) skuObsS.available_quantity = 1;

    let productFetches = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/api/products/")) {
          productFetches += 1;
          return jsonResponse(productFetches === 1 ? makeProduct() : updatedProduct);
        }
        if (url.endsWith("/api/cart") && (!init?.method || init.method === "GET")) {
          return jsonResponse(EMPTY_CART);
        }
        return jsonResponse(
          {
            error: {
              code: "INSUFFICIENT_STOCK",
              message: "Only 1 unit(s) currently available for SKU-OBS-S.",
              details: {
                sku_id: "SKU-OBS-S",
                requested_quantity: 3,
                available_quantity: 1,
              },
            },
          },
          409
        );
      })
    );

    render(<App />);
    await screen.findByRole("heading", { name: "Merino Field Overshirt" });

    // Request qty 3 while UI initially thinks 4 are available
    const incBtn = screen.getByRole("button", { name: "Increase quantity" });
    await user.click(incBtn);
    await user.click(incBtn);
    expect(screen.getByLabelText("Quantity")).toHaveValue(3);

    await user.click(screen.getByRole("button", { name: "Add to cart" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/only 1 left/i);
    // Optimistic count rolled back to 0 and stock/quantity reconciled without reload
    expect(screen.getByTestId("cart-count")).toHaveTextContent("0");
    await waitFor(() => {
      expect(screen.getByTestId("stock-status")).toHaveTextContent(/Only 1 left/i);
      expect(screen.getByLabelText("Quantity")).toHaveValue(1);
    });
  });

  it("reuses the same Idempotency-Key when retrying after a 5xx server failure and emits safe analytics", async () => {
    const user = userEvent.setup();
    const capturedEvents: AnalyticsEvent[] = [];
    setAnalyticsSink((evt) => capturedEvents.push(evt));

    const seenKeys: Array<string | null> = [];
    let postAttempt = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/api/products/")) return jsonResponse(makeProduct());
        if (url.endsWith("/api/cart") && (!init?.method || init.method === "GET")) {
          return jsonResponse(EMPTY_CART);
        }
        postAttempt += 1;
        seenKeys.push(new Headers(init?.headers).get("Idempotency-Key"));

        if (postAttempt === 1) {
          return jsonResponse(
            {
              error: {
                code: "INTERNAL_SERVER_ERROR",
                message: "Unexpected backend error.",
              },
            },
            500
          );
        }

        const okResp: AddToCartResponse = {
          cart: {
            items: [],
            total_item_count: 1,
            subtotal_cents: 18900,
            currency: "AUD",
          },
          added_sku_id: "SKU-OBS-S",
          added_quantity: 1,
          sku_available_quantity: 3,
          idempotent_replay: false,
        };
        return jsonResponse(okResp);
      })
    );

    render(<App />);
    await screen.findByRole("heading", { name: "Merino Field Overshirt" });

    // First attempt fails with 500
    await user.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/safely retry/i);
    expect(screen.getByTestId("cart-count")).toHaveTextContent("0");

    // Retry reuses the exact same Idempotency-Key
    await user.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/Added 1 ×/i);

    expect(seenKeys).toHaveLength(2);
    expect(seenKeys[0]).toBeTruthy();
    expect(seenKeys[0]).toEqual(seenKeys[1]);

    // Verify analytics events emitted without sensitive fields
    const eventNames = capturedEvents.map((e) => e.event);
    expect(eventNames).toContain("view_item");
    expect(eventNames).toContain("add_to_cart");
    expect(JSON.stringify(capturedEvents)).not.toContain("Idempotency-Key");
  });
});
