import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, NetworkError, pdpApi } from "../api/client";
import { trackEvent } from "../domain/analytics";
import {
  clampQuantity,
  getDefaultSelection,
  resolveVariant,
} from "../domain/variantResolver";
import type {
  AddFeedback,
  Cart,
  Product,
  SelectedOptions,
  VariantResolution,
} from "../types/pdp";

const EMPTY_CART: Cart = {
  items: [],
  total_item_count: 0,
  subtotal_cents: 0,
  currency: "AUD",
};

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `pdp-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export interface UseProductDetailResult {
  product: Product | null;
  cart: Cart;
  displayedCartCount: number;
  isOptimisticPending: boolean;
  loadState: "loading" | "error" | "ready";
  loadError: string | null;
  selection: SelectedOptions;
  resolution: VariantResolution | null;
  quantity: number;
  isSubmitting: boolean;
  feedback: AddFeedback | null;
  retryLoad: () => void;
  selectOption: (dimensionName: string, value: string) => void;
  clearSelection: () => void;
  setQuantity: (nextQty: number) => void;
  submitAddToCart: () => Promise<void>;
}

export function useProductDetail(productId: string): UseProductDetailResult {
  const [product, setProduct] = useState<Product | null>(null);
  const [cart, setCart] = useState<Cart>(EMPTY_CART);
  const [optimisticCartDelta, setOptimisticCartDelta] = useState<number>(0);
  const [loadState, setLoadState] = useState<"loading" | "error" | "ready">("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selection, setSelection] = useState<SelectedOptions>({});
  const [quantity, setQuantityState] = useState<number>(1);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<AddFeedback | null>(null);
  const [loadAttempt, setLoadAttempt] = useState<number>(0);

  // Synchronous submission lock prevents duplicate requests even within the same render tick.
  const isSubmittingRef = useRef<boolean>(false);
  // Persisted across transient failures (network/5xx) so user retries remain idempotent.
  const pendingIdempotencyKeyRef = useRef<string | null>(null);
  // Guards silent background stock refreshes against stale out-of-order responses.
  const productSyncSeqRef = useRef<number>(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    setLoadState("loading");
    setLoadError(null);

    // Fetch product and cart in parallel to eliminate client waterfalls.
    Promise.all([
      pdpApi.getProduct(productId, controller.signal),
      pdpApi.getCart(controller.signal),
    ])
      .then(([loadedProduct, loadedCart]) => {
        if (!active) return;
        productSyncSeqRef.current += 1;
        setProduct(loadedProduct);
        setCart(loadedCart);
        setSelection(getDefaultSelection(loadedProduct));
        setQuantityState(1);
        setFeedback(null);
        setLoadState("ready");

        trackEvent("view_item", {
          product_id: loadedProduct.id,
          sku_count: loadedProduct.skus.length,
        });
      })
      .catch((err: unknown) => {
        if (!active) return;
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message =
          err instanceof Error
            ? err.message
            : "Failed to load product details. Please try again.";
        setLoadError(message);
        setLoadState("error");
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [productId, loadAttempt]);

  const resolution: VariantResolution | null = product
    ? resolveVariant(product, selection)
    : null;

  const retryLoad = useCallback(() => {
    setLoadAttempt((n) => n + 1);
  }, []);

  const refreshProductSilently = useCallback(async () => {
    const seq = ++productSyncSeqRef.current;
    try {
      const fresh = await pdpApi.getProduct(productId);
      if (seq !== productSyncSeqRef.current) return;
      setProduct(fresh);
      setQuantityState((prevQty) => {
        const nextRes = resolveVariant(fresh, selection);
        return nextRes.status === "available"
          ? clampQuantity(prevQty, nextRes.sku.available_quantity)
          : 1;
      });
    } catch {
      // Silent refresh is best-effort; explicit SKU stock update already ran.
    }
  }, [productId, selection]);

  const selectOption = useCallback(
    (dimensionName: string, value: string) => {
      if (!product) return;

      const nextSelection: SelectedOptions = {
        ...selection,
        // Clicking an already-selected value toggles it off, allowing incomplete state.
        [dimensionName]: selection[dimensionName] === value ? undefined : value,
      };
      const nextResolution = resolveVariant(product, nextSelection);

      setSelection(nextSelection);
      setFeedback(null);
      pendingIdempotencyKeyRef.current = null;

      if (nextResolution.status === "available") {
        setQuantityState((prev) =>
          clampQuantity(prev, nextResolution.sku.available_quantity)
        );
        trackEvent("select_item", {
          product_id: product.id,
          sku_id: nextResolution.sku.id,
          options: nextResolution.sku.options,
          price_cents: nextResolution.sku.price_cents,
          currency: nextResolution.sku.currency,
          in_stock: true,
        });
      } else if (nextResolution.status === "out_of_stock") {
        setQuantityState(1);
        trackEvent("select_item", {
          product_id: product.id,
          sku_id: nextResolution.sku.id,
          options: nextResolution.sku.options,
          price_cents: nextResolution.sku.price_cents,
          currency: nextResolution.sku.currency,
          in_stock: false,
        });
      } else {
        setQuantityState(1);
      }
    },
    [product, selection]
  );

  const clearSelection = useCallback(() => {
    setSelection({});
    setQuantityState(1);
    setFeedback(null);
    pendingIdempotencyKeyRef.current = null;
  }, []);

  const setQuantity = useCallback(
    (nextQty: number) => {
      if (!resolution || resolution.status !== "available") {
        setQuantityState(1);
        return;
      }
      const clamped = clampQuantity(nextQty, resolution.sku.available_quantity);
      setQuantityState(clamped);
      setFeedback(null);
      pendingIdempotencyKeyRef.current = null;
    },
    [resolution]
  );

  const submitAddToCart = useCallback(async () => {
    if (isSubmittingRef.current || !product || !resolution || resolution.status !== "available") {
      return;
    }

    const targetSku = resolution.sku;
    const boundedQty = clampQuantity(quantity, targetSku.available_quantity);
    if (!pendingIdempotencyKeyRef.current) {
      pendingIdempotencyKeyRef.current = generateIdempotencyKey();
    }
    const idempotencyKey = pendingIdempotencyKeyRef.current;

    isSubmittingRef.current = true;
    setIsSubmitting(true);
    setFeedback(null);
    // Optimistic cart count update (rolled back immediately on any failure).
    setOptimisticCartDelta(boundedQty);

    try {
      const response = await pdpApi.addCartItem({
        skuId: targetSku.id,
        quantity: boundedQty,
        idempotencyKey,
      });

      // Intent succeeded — clear pending key so the next click starts a fresh intent.
      pendingIdempotencyKeyRef.current = null;
      setOptimisticCartDelta(0);
      setCart(response.cart);

      // Update local SKU stock authoritatively without needing a full page reload.
      setProduct((prevProduct) => {
        if (!prevProduct) return prevProduct;
        return {
          ...prevProduct,
          skus: prevProduct.skus.map((sku) =>
            sku.id === targetSku.id
              ? { ...sku, available_quantity: response.sku_available_quantity }
              : sku
          ),
        };
      });

      setQuantityState((prevQty) =>
        clampQuantity(prevQty, response.sku_available_quantity)
      );

      setFeedback({
        kind: "success",
        skuId: targetSku.id,
        message: `Added ${response.added_quantity} × ${product.name} (${Object.values(
          targetSku.options
        ).join(" / ")}) to your cart.`,
      });

      trackEvent("add_to_cart", {
        product_id: product.id,
        sku_id: targetSku.id,
        quantity: response.added_quantity,
        unit_price_cents: targetSku.price_cents,
        currency: targetSku.currency,
      });
    } catch (err: unknown) {
      // Roll back optimistic cart increment on every error path.
      setOptimisticCartDelta(0);

      if (err instanceof ApiError) {
        if (err.code === "INSUFFICIENT_STOCK") {
          pendingIdempotencyKeyRef.current = null;
          const serverAvail = err.details?.["available_quantity"];
          if (typeof serverAvail === "number" && Number.isFinite(serverAvail)) {
            setProduct((prevProduct) => {
              if (!prevProduct) return prevProduct;
              return {
                ...prevProduct,
                skus: prevProduct.skus.map((sku) =>
                  sku.id === targetSku.id
                    ? { ...sku, available_quantity: serverAvail }
                    : sku
                ),
              };
            });
            setQuantityState((prevQty) => clampQuantity(prevQty, serverAvail));
          }
          setFeedback({
            kind: "error",
            category: "insufficient_stock",
            message:
              typeof serverAvail === "number"
                ? serverAvail === 0
                  ? "This variant just sold out. Stock has been updated."
                  : `Stock changed while you were shopping — only ${serverAvail} left. Quantity has been updated.`
                : err.message,
          });
          void refreshProductSilently();
        } else if (err.status >= 500) {
          // Retain pendingIdempotencyKeyRef so clicking retry reuses the same key.
          setFeedback({
            kind: "error",
            category: "server",
            message: `${err.message} You can safely retry without duplicating your cart item.`,
          });
        } else {
          pendingIdempotencyKeyRef.current = null;
          setFeedback({
            kind: "error",
            category: "validation",
            message: err.message,
          });
        }
      } else if (err instanceof NetworkError) {
        // Retain pendingIdempotencyKeyRef so a post-timeout retry is idempotent.
        setFeedback({
          kind: "error",
          category: "network",
          message: `${err.message} Retrying will safely reuse the same request key.`,
        });
      } else {
        setFeedback({
          kind: "error",
          category: "server",
          message: "Something went wrong while adding to cart. Please retry.",
        });
      }
    } finally {
      isSubmittingRef.current = false;
      setIsSubmitting(false);
    }
  }, [product, quantity, refreshProductSilently, resolution]);

  return {
    product,
    cart,
    displayedCartCount: cart.total_item_count + optimisticCartDelta,
    isOptimisticPending: optimisticCartDelta > 0,
    loadState,
    loadError,
    selection,
    resolution,
    quantity,
    isSubmitting,
    feedback,
    retryLoad,
    selectOption,
    clearSelection,
    setQuantity,
    submitAddToCart,
  };
}
