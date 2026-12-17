import { FeedbackBanner } from "./components/FeedbackBanner";
import { HeaderBar } from "./components/HeaderBar";
import { ProductGallery } from "./components/ProductGallery";
import { QuantitySelector } from "./components/QuantitySelector";
import { VariantSelector } from "./components/VariantSelector";
import { formatPrice } from "./domain/variantResolver";
import { useProductDetail } from "./hooks/useProductDetail";
import type { VariantResolution } from "./types/pdp";

const DEFAULT_PRODUCT_ID = "merino-overshirt";

function renderPriceAndStock(resolution: VariantResolution) {
  switch (resolution.status) {
    case "available": {
      const { sku } = resolution;
      const isLow = sku.available_quantity <= 2;
      return (
        <div className="pricing-row">
          <p className="price" data-testid="selected-price">
            {formatPrice(sku.price_cents, sku.currency)}
          </p>
          <span
            className={`stock-pill ${isLow ? "stock-pill--low" : "stock-pill--ok"}`}
            data-testid="stock-status"
          >
            {isLow
              ? `Low stock · Only ${sku.available_quantity} left`
              : `In stock · ${sku.available_quantity} available`}
          </span>
        </div>
      );
    }

    case "out_of_stock": {
      const { sku } = resolution;
      return (
        <div className="pricing-row">
          <p className="price" data-testid="selected-price">
            {formatPrice(sku.price_cents, sku.currency)}
          </p>
          <span className="stock-pill stock-pill--oos" data-testid="stock-status">
            Out of stock
          </span>
        </div>
      );
    }

    case "invalid_combination": {
      const comboLabel = Object.values(resolution.selectedOptions).join(" / ");
      const altHint =
        resolution.availableAlternatives.length > 0
          ? ` Available sizes: ${resolution.availableAlternatives.join(", ")}.`
          : "";
      return (
        <div className="pricing-row pricing-row--stacked">
          <p className="price price--muted" data-testid="selected-price">
            Unavailable
          </p>
          <span
            className="stock-pill stock-pill--invalid"
            data-testid="stock-status"
            role="status"
            aria-live="polite"
          >
            {comboLabel} is not available.{altHint}
          </span>
        </div>
      );
    }

    case "incomplete": {
      const [minPrice, maxPrice] = resolution.priceRangeCents;
      const priceText =
        minPrice === maxPrice
          ? formatPrice(minPrice, resolution.currency)
          : `${formatPrice(minPrice, resolution.currency)} – ${formatPrice(
              maxPrice,
              resolution.currency
            )}`;
      const missingText = resolution.missingDimensions
        .map((dim) => dim.label.toLowerCase())
        .join(" and ");
      return (
        <div className="pricing-row">
          <p className="price" data-testid="selected-price">
            {priceText}
          </p>
          <span className="stock-pill stock-pill--neutral" data-testid="stock-status">
            Select {missingText} to check stock
          </span>
        </div>
      );
    }
  }
}

function getCtaLabel(resolution: VariantResolution, isSubmitting: boolean): string {
  if (isSubmitting) return "Adding to cart…";
  switch (resolution.status) {
    case "available":
      return "Add to cart";
    case "out_of_stock":
      return "Out of stock";
    case "invalid_combination":
      return "Combination unavailable";
    case "incomplete":
      return `Select ${resolution.missingDimensions
        .map((d) => d.label.toLowerCase())
        .join(" & ")}`;
  }
}

export interface AppProps {
  productId?: string;
}

export function App({ productId = DEFAULT_PRODUCT_ID }: AppProps) {
  const {
    product,
    cart,
    displayedCartCount,
    isOptimisticPending,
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
  } = useProductDetail(productId);

  const canAddToCart =
    resolution !== null && resolution.status === "available" && !isSubmitting;
  const maxStock =
    resolution && resolution.status === "available"
      ? resolution.sku.available_quantity
      : 0;

  return (
    <div className="app-shell">
      <HeaderBar
        cart={cart}
        displayedCartCount={displayedCartCount}
        isOptimisticPending={isOptimisticPending}
      />

      <main className="main-content">
        {loadState === "loading" ? (
          <section
            className="state-card"
            role="status"
            aria-live="polite"
            aria-busy="true"
            data-testid="loading-state"
          >
            <div className="skeleton-grid">
              <div className="skeleton-box skeleton-box--media" />
              <div className="skeleton-col">
                <div className="skeleton-line skeleton-line--lg" />
                <div className="skeleton-line skeleton-line--md" />
                <div className="skeleton-line skeleton-line--sm" />
                <div className="skeleton-line skeleton-line--btn" />
              </div>
            </div>
            <p className="sr-only">Loading product details…</p>
          </section>
        ) : loadState === "error" || !product || !resolution ? (
          <section
            className="state-card state-card--error"
            role="alert"
            aria-live="assertive"
            data-testid="load-error-state"
          >
            <h1 className="state-card__title">Could not load product</h1>
            <p className="state-card__message">
              {loadError ?? "An unexpected error occurred."}
            </p>
            <button type="button" className="primary-btn" onClick={retryLoad}>
              Retry
            </button>
          </section>
        ) : (
          <article className="pdp-grid" aria-labelledby="pdp-product-title">
            <ProductGallery
              product={product}
              selection={selection}
              resolution={resolution}
              onSelectColour={(colour) => {
                const primary = product.options[0];
                if (primary) selectOption(primary.name, colour);
              }}
            />

            <section className="pdp-details">
              <div className="pdp-heading">
                <p className="pdp-subtitle">{product.subtitle}</p>
                <h1 id="pdp-product-title" className="pdp-title">
                  {product.name}
                </h1>
                {resolution.status === "available" ||
                resolution.status === "out_of_stock" ? (
                  <p className="pdp-sku" data-testid="selected-sku">
                    SKU: {resolution.sku.id}
                  </p>
                ) : null}
              </div>

              {renderPriceAndStock(resolution)}

              <p className="pdp-description">{product.description}</p>

              <VariantSelector
                product={product}
                selection={selection}
                disabled={isSubmitting}
                onSelect={selectOption}
                onClear={clearSelection}
              />

              <div className="purchase-controls">
                <QuantitySelector
                  quantity={quantity}
                  maxStock={maxStock}
                  disabled={!canAddToCart}
                  onChange={setQuantity}
                />

                <button
                  type="button"
                  className="primary-btn primary-btn--full"
                  disabled={!canAddToCart}
                  aria-busy={isSubmitting}
                  onClick={() => void submitAddToCart()}
                >
                  {isSubmitting ? (
                    <span className="btn-spinner" aria-hidden="true" />
                  ) : null}
                  <span>{getCtaLabel(resolution, isSubmitting)}</span>
                </button>
              </div>

              <FeedbackBanner feedback={feedback} />
            </section>
          </article>
        )}
      </main>
    </div>
  );
}

export default App;
