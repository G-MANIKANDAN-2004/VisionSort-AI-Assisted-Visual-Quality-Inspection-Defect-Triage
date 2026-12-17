# Category model weights

Place the approved Ultralytics YOLO weights in this directory using these names:

- `steel-metal.pt`
- `electronics.pt`
- `agriculture.pt`
- `plastic.pt`
- `textiles.pt`
- `other-materials.pt`

VisionSort selects a weight file from the selected product's category and runs
that model independently for every uploaded view. When a category weight is
not installed, the API marks the result as simulated and uses the development
fallback detector. That fallback is for workflow development and must not be
treated as a trained quality inspection model.

For image-only automatic category recognition, add a separately trained
Ultralytics image-classification model as `category-classifier.pt`. It must
emit category classes such as `steel_metal`, `electronics`, `plastic`,
`agriculture`, or `textiles`. A bottle class on its own is treated as an
ambiguous material and requires human confirmation. Category identification
and defect detection are separate model stages. The classifier uses a 0.75
minimum confidence; below that, VisionSort returns `UNKNOWN` and does not
select a defect model.

The first 10 images can validate the capture/upload and storage workflow, but
10 examples from one category cannot train a useful multi-category classifier.
Train and validate category and defect models using a suitably labelled,
balanced dataset before relying on automated quality decisions.
