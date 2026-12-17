import { resolvePreviewImage } from "../domain/variantResolver";
import type { Product, SelectedOptions, VariantResolution } from "../types/pdp";

interface ProductGalleryProps {
  product: Product;
  selection: SelectedOptions;
  resolution: VariantResolution;
  onSelectColour: (colour: string) => void;
}

export function ProductGallery({
  product,
  selection,
  resolution,
  onSelectColour,
}: ProductGalleryProps) {
  const hero = resolvePreviewImage(product, selection, resolution);
  const colourDim = product.options[0];

  // Build one representative thumbnail per colour option for quick visual switching.
  const thumbnails = colourDim
    ? colourDim.values
        .map((colour) => {
          const sampleSku = product.skus.find(
            (sku) => sku.options[colourDim.name] === colour
          );
          return sampleSku ? { colour, imageUrl: sampleSku.image_url } : null;
        })
        .filter((item): item is { colour: string; imageUrl: string } => item !== null)
    : [];

  return (
    <div className="gallery">
      <div className="gallery__stage">
        <img
          src={hero.src}
          alt={hero.alt}
          className="gallery__image"
          data-testid="product-hero-image"
        />
      </div>

      {thumbnails.length > 0 && colourDim ? (
        <div className="gallery__thumbs" role="group" aria-label="Colour gallery previews">
          {thumbnails.map(({ colour, imageUrl }) => {
            const isActive = selection[colourDim.name] === colour;
            return (
              <button
                key={colour}
                type="button"
                className={`gallery__thumb-btn ${
                  isActive ? "gallery__thumb-btn--active" : ""
                }`}
                aria-pressed={isActive}
                aria-label={`Preview ${colour}`}
                onClick={() => onSelectColour(colour)}
              >
                <img src={imageUrl} alt="" className="gallery__thumb-img" />
                <span className="gallery__thumb-label">{colour}</span>
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
