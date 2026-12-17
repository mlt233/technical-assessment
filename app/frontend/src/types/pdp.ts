export interface OptionDimension {
  name: string;
  label: string;
  values: string[];
}

export interface SKU {
  id: string;
  price_cents: number;
  currency: string;
  available_quantity: number;
  image_url: string;
  options: Record<string, string>;
}

export interface Product {
  id: string;
  name: string;
  subtitle: string;
  description: string;
  default_image_url: string;
  options: OptionDimension[];
  skus: SKU[];
}

export interface CartItem {
  sku_id: string;
  product_id: string;
  product_name: string;
  options: Record<string, string>;
  unit_price_cents: number;
  currency: string;
  quantity: number;
  line_total_cents: number;
  image_url: string;
}

export interface Cart {
  items: CartItem[];
  total_item_count: number;
  subtotal_cents: number;
  currency: string;
}

export interface AddToCartResponse {
  cart: Cart;
  added_sku_id: string;
  added_quantity: number;
  sku_available_quantity: number;
  idempotent_replay: boolean;
}

export interface StructuredErrorPayload {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

export type SelectedOptions = Record<string, string | undefined>;

export type OptionValueStatus = "available" | "out_of_stock" | "unavailable";

export type VariantResolution =
  | {
      status: "incomplete";
      missingDimensions: OptionDimension[];
      priceRangeCents: [number, number];
      currency: string;
    }
  | {
      status: "invalid_combination";
      selectedOptions: Record<string, string>;
      availableAlternatives: string[];
    }
  | {
      status: "out_of_stock";
      sku: SKU;
    }
  | {
      status: "available";
      sku: SKU;
    };

export type AddFeedback =
  | {
      kind: "success";
      message: string;
      skuId: string;
    }
  | {
      kind: "error";
      category: "validation" | "insufficient_stock" | "server" | "network";
      message: string;
    };
