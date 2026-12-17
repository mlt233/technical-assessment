import type { ChangeEvent } from "react";

interface QuantitySelectorProps {
  quantity: number;
  maxStock: number;
  disabled: boolean;
  onChange: (nextQty: number) => void;
}

export function QuantitySelector({
  quantity,
  maxStock,
  disabled,
  onChange,
}: QuantitySelectorProps) {
  const effectiveDisabled = disabled || maxStock <= 0;

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = event.target.value;
    if (raw === "") {
      onChange(1);
      return;
    }
    const parsed = Number.parseInt(raw, 10);
    if (!Number.isNaN(parsed)) {
      onChange(parsed);
    }
  };

  return (
    <div className="quantity-field">
      <div className="quantity-field__top">
        <label htmlFor="pdp-quantity-input" className="quantity-field__label">
          Quantity
        </label>
        {maxStock > 0 ? (
          <span className="quantity-field__hint">{maxStock} available</span>
        ) : null}
      </div>

      <div className="quantity-stepper">
        <button
          type="button"
          className="quantity-stepper__btn"
          aria-label="Decrease quantity"
          disabled={effectiveDisabled || quantity <= 1}
          onClick={() => onChange(quantity - 1)}
        >
          −
        </button>
        <input
          id="pdp-quantity-input"
          type="number"
          inputMode="numeric"
          className="quantity-stepper__input"
          min={1}
          max={Math.max(1, maxStock)}
          value={quantity}
          disabled={effectiveDisabled}
          aria-label="Quantity"
          onChange={handleInputChange}
        />
        <button
          type="button"
          className="quantity-stepper__btn"
          aria-label="Increase quantity"
          disabled={effectiveDisabled || quantity >= maxStock}
          onClick={() => onChange(quantity + 1)}
        >
          +
        </button>
      </div>
    </div>
  );
}
