# VisionSort reference image library

The source reference library is `backend/Reference_Images/`, matching the requested on-disk organization. The backend registers its contents in two storage layers:

- Product metadata and reference-image records live in the configured SQL database (`products` and `reference_images`).
- The source originals remain under `backend/Reference_Images/`; registered copies used by the `/files` endpoint live under `STORAGE_DIR/references/`. Inspection uploads remain under the separate inspection storage paths.

No reference images are generated or registered by startup. The demo images under `frontend/image-inspection/assets/` and historic files under `storage/uploads/` are not approved reference images and are not used as such.

## Product organization

Use `product_code` for the folder ID (for example `LAP_001`), `category` for the main group and `subcategory` for the product family. Keep material, product type, manufacturer and model number as separate fields. The optional `parent_product_id` creates a product/component relationship: for example, a laptop can be the parent of its motherboard, processor and RAM products. `GET /api/products/taxonomy` returns the built-in starting taxonomy; `GET /api/products/catalog` returns registered products grouped by category and subcategory.

The starting main categories are Electronics and Electronic Devices, Personal Accessories, Water Bottles, Agricultural Products and Machinery, and Tools and Equipment. The taxonomy can be extended for additional product lines.

## Register products

An administrator or supervisor creates a product through `POST /api/products` with JSON such as:

```json
{
  "name": "Example Copper Bottle Model A",
  "category": "Water Bottles",
  "subcategory": "Copper",
  "product_type": "Insulated water bottle",
  "manufacturer": "Manufacturer name",
  "model_number": "MODEL-A",
  "material": "Copper",
  "parent_product_id": null,
  "defect_labels": "Dent, crack, corrosion",
  "critical_labels": "Crack",
  "conf_threshold": 0.6,
  "fail_count": 2
}
```

For an internal component that needs its own identification and inspection, create it as a child product with its own model and reference views. Alternatively, attach a component photograph to the parent as an internal reference with a component name.

## Upload reference views

Register a product record first, including its unique product code. There are two ways to add reference images:

1. In Product Management, open the reference-image control for a product. Select the image scope, angle, and original file. Internal images require a component name.
2. Place files in the folder structure below, then run `python -m backend.import_reference_images` from the project root to validate, copy and index them. The command applies the app's database migrations first. Re-running the importer updates the same source files rather than creating duplicate rows.

The direct upload API is multipart `POST /api/products/{product_id}/reference-images` with fields `file`, `view_name`, `image_scope` (`external` or `internal`), and `component_name`.

```text
backend/Reference_Images/<Category>/<Subcategory>/<PRODUCT_CODE>/External/front.jpg
backend/Reference_Images/<Category>/<Subcategory>/<PRODUCT_CODE>/External/back.jpg
backend/Reference_Images/<Category>/<Subcategory>/<PRODUCT_CODE>/External/side.jpg
backend/Reference_Images/<Category>/<Subcategory>/<PRODUCT_CODE>/Internal/motherboard/front.jpg
```

Front and Back are required for manual product matching; Side is optional. Internal images go under a component-named folder. The directory product code must match a product record's `product_code`.

Typical external views are `front`, `back`, `side`, `left`, `right`, `top`, and `bottom`. Internal laptop images can use `image_scope=internal` and component names such as `motherboard`, `processor`, `RAM`, `storage`, `cooling fan`, or `battery`. Keep different models as different product records; multiple reference files for the same model and angle are supported.

The upload is validated, stored byte-for-byte under a sanitized category/subcategory/product/scope/component folder, and indexed in the database. VisionSort computes a compact 64-bit perceptual hash once at registration. The original file remains available for display.

## Inspection matching and defects

For a manual inspection, Front and Back uploads are required; Side is optional. The backend requires a readable reference image for every uploaded angle before detection starts. It evaluates each product's reference sets separately by scope and component, comparing Front only with Front, Back only with Back, and Side only with Side. It never combines an external laptop angle with an internal motherboard angle in one candidate set. Candidates are ranked by average per-angle perceptual-hash similarity, and the matching original URL for every uploaded angle is returned.

After product selection, each uploaded view is independently sent through the detector configured for that product category. Detections keep their view name, label, confidence and box. The overall decision combines the per-view outcomes; the results page displays the original and uploaded pair for each angle and the findings for that view.

Perceptual hash is a lightweight initial matcher and is sensitive to framing, lighting and background. It is not a deep image embedding and cannot prove physical identity. Calibrate or replace it with a trained retrieval model using your real product images. Defect claims require trained category-specific detector weights; if weights are absent, VisionSort returns `NEEDS_REVIEW` and does not invent defect boxes.

## Current library contents

The project currently contains no registered reference-image records or approved reference files. The database tables, product taxonomy, upload UI/API, folder importer and storage layout are ready for your genuine product images, but the library is not populated until those source images are supplied and uploaded. Existing inspection uploads and the example `LAP_001` path are not original references and must not be treated as product data.
