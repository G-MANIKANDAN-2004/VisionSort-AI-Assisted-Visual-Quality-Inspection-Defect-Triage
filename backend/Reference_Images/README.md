# Original product reference images

This folder contains the category and subcategory structure for VisionSort's genuine reference images. The folders are empty templates; no sample or generated images have been added.

## Add a product

1. Create the product in VisionSort Product Management and assign a unique **Product code**.
2. Copy the `_PRODUCT_CODE_` template in the matching subcategory once per product, then rename each copy to that product's exact code.
3. Put original exterior images in `External`. Use filenames such as `front.jpg`, `back.jpg`, `side.jpg`, `top.jpg`, or `bottom.jpg`. Front and Back are required for manual inspection; Side is optional.
4. For internal components, create or rename a folder under `Internal` for each component, such as `motherboard`, `processor`, `RAM`, or `battery`. Store its angle images there.
5. From the project root, run `python -m backend.import_reference_images` to validate and index the files in VisionSort.

Example:

```text
Electronics/Laptops/LAP_001/External/front.jpg
Electronics/Laptops/LAP_001/External/back.jpg
Electronics/Laptops/LAP_001/External/side.jpg
Electronics/Laptops/LAP_001/Internal/motherboard/front.jpg
Electronics/Laptops/LAP_001/Internal/RAM/front.jpg
```

The product code in the folder must match the product code in Product Management. Keep the source images in this library; the importer registers and copies them into the backend's served reference storage.
