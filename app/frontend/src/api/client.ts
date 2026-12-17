import type {
  AddToCartResponse,
  Cart,
  Product,
  StructuredErrorPayload,
} from "../types/pdp";

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly details?: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details?: Record<string, unknown>
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export class NetworkError extends Error {
  constructor(message = "Unable to reach the server. Check your connection and retry.") {
    super(message);
    this.name = "NetworkError";
  }
}

function isStructuredError(value: unknown): value is StructuredErrorPayload {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  if (typeof candidate["error"] !== "object" || candidate["error"] === null) {
    return false;
  }
  const errObj = candidate["error"] as Record<string, unknown>;
  return typeof errObj["code"] === "string" && typeof errObj["message"] === "string";
}

async function parseJsonSafe(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        Accept: "application/json",
        ...init?.headers,
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new NetworkError();
  }

  const parsed = await parseJsonSafe(response);

  if (!response.ok) {
    if (isStructuredError(parsed)) {
      throw new ApiError(
        response.status,
        parsed.error.code,
        parsed.error.message,
        parsed.error.details
      );
    }
    throw new ApiError(
      response.status,
      `HTTP_${response.status}`,
      response.status >= 500
        ? "The server encountered an unexpected error. Please try again."
        : `Request failed with status ${response.status}.`
    );
  }

  return parsed as T;
}

export const pdpApi = {
  getProduct(productId: string, signal?: AbortSignal): Promise<Product> {
    return requestJson<Product>(`/api/products/${encodeURIComponent(productId)}`, {
      method: "GET",
      signal,
    });
  },

  getCart(signal?: AbortSignal): Promise<Cart> {
    return requestJson<Cart>("/api/cart", {
      method: "GET",
      signal,
    });
  },

  addCartItem(params: {
    skuId: string;
    quantity: number;
    idempotencyKey: string;
  }): Promise<AddToCartResponse> {
    return requestJson<AddToCartResponse>("/api/cart/items", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": params.idempotencyKey,
      },
      body: JSON.stringify({
        sku_id: params.skuId,
        quantity: params.quantity,
      }),
    });
  },
};
