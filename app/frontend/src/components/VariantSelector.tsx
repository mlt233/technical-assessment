import {
  getOptionValueStatus,
  hasAnySkuForOption,
} from "../domain/variantResolver";
import type { Product, SelectedOptions } from "../types/pdp";

const COLOUR_SWATCHES: Record<string, string> = {
  Obsidian: "#1f242b",
  Sage: "#4b6354",
  Sand: "#b89f82",
};

interface VariantSelectorProps {
  product: Product;
  selection: SelectedOptions;
  disabled?: boolean;
  onSelect: (dimensionName: string, value: string) => void;
  onClear: () => void;
}

export function VariantSelector({
  product,
  selection,
  disabled = false,
  onSelect,
  onClear,
}: VariantSelectorProps) {
  const hasAnySelected = Object.values(selection).some((v) => v !== undefined);

  return (
    <div className="variant-selector">
      {product.options.map((dim, dimIndex) => {
        const selectedVal = selection[dim.name];
        const isPrimary = dimIndex === 0;

        return (
          <fieldset key={dim.name} className="option-group">
            <div className="option-group__header">
              <legend className="option-group__legend">
                {dim.label}
                {selectedVal ? (
                  <span className="option-group__selected">: {selectedVal}</span>
                ) : (
                  <span className="option-group__missing"> — Select one</span>
                )}
              </legend>
              {dimIndex === 0 && hasAnySelected ? (
                <button
                  type="button"
                  className="clear-selection-btn"
                  onClick={onClear}
                  disabled={disabled}
                >
                  Clear selection
                </button>
              ) : null}
            </div>

            <div className="option-pills" role="group" aria-label={dim.label}>
              {dim.values.map((value) => {
                const isSelected = selectedVal === value;
                const contextualStatus = getOptionValueStatus(
                  product,
                  selection,
                  dim.name,
                  value
                );
                const existsAnywhere = hasAnySkuForOption(product, dim.name, value);

                // Primary dimension remains selectable whenever any SKU exists for it
                // (allowing users to switch colour freely); secondary dimensions
                // explicitly disable impossible combinations for the chosen colour.
                const isImpossible = isPrimary
                  ? !existsAnywhere
                  : contextualStatus === "unavailable";
                const isOutOfStock = !isImpossible && contextualStatus === "out_of_stock";
                const isButtonDisabled = disabled || (isImpossible && !isSelected);

                const swatchHex =
                  dim.name === "colour" ? COLOUR_SWATCHES[value] : undefined;

                const statusSuffix = isImpossible
                  ? " (Unavailable combination)"
                  : isOutOfStock
                    ? " (Out of stock)"
                    : "";

                return (
                  <button
                    key={value}
                    type="button"
                    className={[
                      "option-pill",
                      isSelected ? "option-pill--selected" : "",
                      isImpossible ? "option-pill--unavailable" : "",
                      isOutOfStock ? "option-pill--oos" : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    aria-pressed={isSelected}
                    aria-label={`${dim.label} ${value}${statusSuffix}`}
                    disabled={isButtonDisabled}
                    onClick={() => onSelect(dim.name, value)}
                  >
                    {swatchHex ? (
                      <span
                        className="option-pill__swatch"
                        style={{ backgroundColor: swatchHex }}
                        aria-hidden="true"
                      />
                    ) : null}
                    <span>{value}</span>
                    {isImpossible ? (
                      <span className="option-pill__tag">N/A</span>
                    ) : isOutOfStock ? (
                      <span className="option-pill__tag">Sold out</span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </fieldset>
        );
      })}
    </div>
  );
}
