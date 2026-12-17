import type {
  OptionDimension,
  OptionValueStatus,
  Product,
  SKU,
  SelectedOptions,
  VariantResolution,
} from "../types/pdp";

/**
 * Resolve the current user selection against the product's option dimensions and SKUs.
 * Pure function — derived during render without effects so UI never drifts out of sync.
 */
export function resolveVariant(
  product: Product,
  selection: SelectedOptions
): VariantResolution {
  const missingDimensions: OptionDimension[] = [];
  const completeSelection: Record<string, string> = {};

  for (const dim of product.options) {
    const val = selection[dim.name];
    if (val === undefined || val === "") {
      missingDimensions.push(dim);
    } else {
      completeSelection[dim.name] = val;
    }
  }

  if (missingDimensions.length > 0) {
    const [minPrice, maxPrice, currency] = computePriceRange(product.skus);
    return {
      status: "incomplete",
      missingDimensions,
      priceRangeCents: [minPrice, maxPrice],
      currency,
    };
  }

  const matched = product.skus.find((sku) =>
    product.options.every((dim) => sku.options[dim.name] === completeSelection[dim.name])
  );

  if (!matched) {
    const primaryDim = product.options[0];
    const secondaryDim = product.options[1];
    const availableAlternatives: string[] = [];

    if (primaryDim && secondaryDim) {
      const primaryVal = completeSelection[primaryDim.name];
      for (const sku of product.skus) {
        if (sku.options[primaryDim.name] === primaryVal) {
          const alt = sku.options[secondaryDim.name];
          if (alt !== undefined && !availableAlternatives.includes(alt)) {
            availableAlternatives.push(alt);
          }
        }
      }
    }

    return {
      status: "invalid_combination",
      selectedOptions: completeSelection,
      availableAlternatives,
    };
  }

  if (matched.available_quantity <= 0) {
    return {
      status: "out_of_stock",
      sku: matched,
    };
  }

  return {
    status: "available",
    sku: matched,
  };
}

/**
 * Determine whether an option value in a given dimension is available, out of stock,
 * or impossible given the currently selected values in all *other* dimensions.
 */
export function getOptionValueStatus(
  product: Product,
  selection: SelectedOptions,
  dimensionName: string,
  optionValue: string
): OptionValueStatus {
  const matchingSkus = product.skus.filter((sku) => {
    if (sku.options[dimensionName] !== optionValue) {
      return false;
    }
    for (const dim of product.options) {
      if (dim.name === dimensionName) {
        continue;
      }
      const otherSelected = selection[dim.name];
      if (otherSelected !== undefined && sku.options[dim.name] !== otherSelected) {
        return false;
      }
    }
    return true;
  });

  if (matchingSkus.length === 0) {
    return "unavailable";
  }
  if (matchingSkus.some((sku) => sku.available_quantity > 0)) {
    return "available";
  }
  return "out_of_stock";
}

/**
 * Check if an option value exists on *any* SKU regardless of other dimensions.
 * Used for primary dimension (e.g. Colour) so users can always switch colour freely
 * while secondary dimensions disable impossible combinations.
 */
export function hasAnySkuForOption(
  product: Product,
  dimensionName: string,
  optionValue: string
): boolean {
  return product.skus.some((sku) => sku.options[dimensionName] === optionValue);
}

/**
 * Pick a sensible initial selection: first in-stock SKU, falling back to first SKU.
 */
export function getDefaultSelection(product: Product): SelectedOptions {
  const preferred =
    product.skus.find((sku) => sku.available_quantity > 0) ?? product.skus[0];
  if (!preferred) {
    return {};
  }
  const selection: SelectedOptions = {};
  for (const dim of product.options) {
    selection[dim.name] = preferred.options[dim.name];
  }
  return selection;
}

/**
 * Resolve the preview image URL: exact SKU image when resolved, else matching
 * colour image when colour is chosen, else product default image.
 */
export function resolvePreviewImage(
  product: Product,
  selection: SelectedOptions,
  resolution: VariantResolution
): { src: string; alt: string } {
  if (resolution.status === "available" || resolution.status === "out_of_stock") {
    const label = product.options
      .map((dim) => resolution.sku.options[dim.name])
      .filter(Boolean)
      .join(" / ");
    return {
      src: resolution.sku.image_url,
      alt: `${product.name} — ${label}`,
    };
  }

  const primaryDim = product.options[0];
  const primaryVal = primaryDim ? selection[primaryDim.name] : undefined;
  if (primaryDim && primaryVal) {
    const colourMatch = product.skus.find(
      (sku) => sku.options[primaryDim.name] === primaryVal
    );
    if (colourMatch) {
      return {
        src: colourMatch.image_url,
        alt: `${product.name} in ${primaryVal}`,
      };
    }
  }

  return {
    src: product.default_image_url,
    alt: product.name,
  };
}

/**
 * Clamp requested quantity into the valid range [1, availableStock].
 * Returns 1 when availableStock <= 0 (quantity controls are disabled in that state).
 */
export function clampQuantity(quantity: number, availableStock: number): number {
  if (!Number.isFinite(quantity) || availableStock <= 0) {
    return 1;
  }
  const normalized = Math.floor(quantity);
  if (normalized < 1) {
    return 1;
  }
  if (normalized > availableStock) {
    return availableStock;
  }
  return normalized;
}

export function computePriceRange(skus: readonly SKU[]): [number, number, string] {
  const first = skus[0];
  if (!first) {
    return [0, 0, "AUD"];
  }
  let min = first.price_cents;
  let max = first.price_cents;
  for (let i = 1; i < skus.length; i += 1) {
    const sku = skus[i];
    if (!sku) continue;
    if (sku.price_cents < min) min = sku.price_cents;
    if (sku.price_cents > max) max = sku.price_cents;
  }
  return [min, max, first.currency];
}

export function formatPrice(cents: number, currency: string): string {
  return new Intl.NumberFormat("en-AU", {
    style: "currency",
    currency,
  }).format(cents / 100);
}
