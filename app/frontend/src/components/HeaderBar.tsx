import { useEffect, useState } from "react";
import { formatPrice } from "../domain/variantResolver";
import type { Cart } from "../types/pdp";

interface HeaderBarProps {
  cart: Cart;
  displayedCartCount: number;
  isOptimisticPending: boolean;
}

export function HeaderBar({
  cart,
  displayedCartCount,
  isOptimisticPending,
}: HeaderBarProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen]);

  return (
    <header className="site-header">
      <div className="site-header__inner">
        <div className="brand">
          <span className="brand__mark" aria-hidden="true">
            A
          </span>
          <span className="brand__name">Atelier Merino</span>
        </div>

        <div className="cart-trigger-wrap">
          <button
            type="button"
            className="cart-button"
            aria-expanded={drawerOpen}
            aria-controls="cart-summary-panel"
            aria-label={`Shopping cart, ${displayedCartCount} ${
              displayedCartCount === 1 ? "item" : "items"
            }`}
            onClick={() => setDrawerOpen((prev) => !prev)}
          >
            <span className="cart-button__label">Cart</span>
            <span
              className={`cart-badge ${
                isOptimisticPending ? "cart-badge--pending" : ""
              }`}
              data-testid="cart-count"
              aria-live="polite"
            >
              {displayedCartCount}
            </span>
          </button>

          {drawerOpen ? (
            <section
              id="cart-summary-panel"
              className="cart-popover"
              aria-label="Cart summary"
            >
              <div className="cart-popover__head">
                <h2 className="cart-popover__title">Your Cart</h2>
                <button
                  type="button"
                  className="icon-close-btn"
                  aria-label="Close cart summary"
                  onClick={() => setDrawerOpen(false)}
                >
                  ×
                </button>
              </div>

              {cart.items.length === 0 ? (
                <p className="cart-popover__empty">Your cart is currently empty.</p>
              ) : (
                <>
                  <ul className="cart-popover__list">
                    {cart.items.map((item) => (
                      <li key={item.sku_id} className="cart-popover__item">
                        <img
                          src={item.image_url}
                          alt={`${item.product_name} (${Object.values(
                            item.options
                          ).join(" / ")})`}
                          className="cart-popover__thumb"
                        />
                        <div className="cart-popover__meta">
                          <div className="cart-popover__name">{item.product_name}</div>
                          <div className="cart-popover__variant">
                            {Object.values(item.options).join(" · ")} · Qty {item.quantity}
                          </div>
                        </div>
                        <div className="cart-popover__price">
                          {formatPrice(item.line_total_cents, item.currency)}
                        </div>
                      </li>
                    ))}
                  </ul>
                  <div className="cart-popover__footer">
                    <span>Subtotal</span>
                    <strong>{formatPrice(cart.subtotal_cents, cart.currency)}</strong>
                  </div>
                </>
              )}
            </section>
          ) : null}
        </div>
      </div>
    </header>
  );
}
