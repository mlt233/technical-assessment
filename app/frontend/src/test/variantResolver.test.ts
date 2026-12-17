import { describe, expect, it } from "vitest";
import {
  clampQuantity,
  getDefaultSelection,
  getOptionValueStatus,
  resolveVariant,
} from "../domain/variantResolver";
import type { Product } from "../types/pdp";

const SAMPLE_PRODUCT: Product = {
  id: "merino-overshirt",
  name: "Merino Field Overshirt",
  subtitle: "320gsm Merino",
  description: "Heavyweight merino overshirt.",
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
    {
      id: "SKU-SAG-L",
      price_cents: 20500,
      currency: "AUD",
      available_quantity: 2,
      image_url: "/api/assets/SKU-SAG-L.svg",
      options: { colour: "Sage", size: "L" },
    },
  ],
};

describe("variantResolver", () => {
  it("resolves available, out-of-stock, invalid, and incomplete selections", () => {
    const avail = resolveVariant(SAMPLE_PRODUCT, { colour: "Obsidian", size: "S" });
    expect(avail.status).toBe("available");
    if (avail.status === "available") {
      expect(avail.sku.id).toBe("SKU-OBS-S");
    }

    const oos = resolveVariant(SAMPLE_PRODUCT, { colour: "Obsidian", size: "L" });
    expect(oos.status).toBe("out_of_stock");
    if (oos.status === "out_of_stock") {
      expect(oos.sku.id).toBe("SKU-OBS-L");
    }

    const invalid = resolveVariant(SAMPLE_PRODUCT, { colour: "Sand", size: "L" });
    expect(invalid.status).toBe("invalid_combination");
    if (invalid.status === "invalid_combination") {
      expect(invalid.availableAlternatives).toEqual(["S", "M"]);
    }

    const incomplete = resolveVariant(SAMPLE_PRODUCT, { colour: "Sand" });
    expect(incomplete.status).toBe("incomplete");
    if (incomplete.status === "incomplete") {
      expect(incomplete.missingDimensions.map((d) => d.name)).toEqual(["size"]);
      expect(incomplete.priceRangeCents).toEqual([18500, 20500]);
    }
  });

  it("reports contextual option availability accurately", () => {
    expect(
      getOptionValueStatus(SAMPLE_PRODUCT, { colour: "Sand", size: "S" }, "size", "L")
    ).toBe("unavailable");
    expect(
      getOptionValueStatus(SAMPLE_PRODUCT, { colour: "Obsidian", size: "S" }, "size", "L")
    ).toBe("out_of_stock");
    expect(
      getOptionValueStatus(SAMPLE_PRODUCT, { colour: "Obsidian", size: "S" }, "size", "M")
    ).toBe("available");
  });

  it("clamps quantities strictly within 1..availableStock", () => {
    expect(clampQuantity(0, 5)).toBe(1);
    expect(clampQuantity(-4, 5)).toBe(1);
    expect(clampQuantity(9, 4)).toBe(4);
    expect(clampQuantity(2.9, 4)).toBe(2);
    expect(clampQuantity(5, 0)).toBe(1);
    expect(clampQuantity(Number.NaN, 3)).toBe(1);
  });

  it("selects the first in-stock SKU by default", () => {
    expect(getDefaultSelection(SAMPLE_PRODUCT)).toEqual({
      colour: "Obsidian",
      size: "S",
    });
  });
});
