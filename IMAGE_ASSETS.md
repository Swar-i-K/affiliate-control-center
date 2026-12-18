# Automatic product image downloader

The Generate Video from Project workflow downloads image URLs before handing a project to amazon-video-agent, then commits newly downloaded assets and the report back into the repository.

## Configuration

For a single review, put this in projects/<ASIN>/facts.yaml:

    asin: B0EXAMPLE
    image_urls:
      - "https://your-authorized-host.example/images/front.jpg"
      - "https://your-authorized-host.example/images/detail.jpg"

For list/comparison projects, URLs can be placed in each product's facts.yaml, directly in the list.yaml product item, or in a top-level ASIN map:

    products:
      - id: B0EXAMPLE
        label: "Best overall"
        image_urls:
          - "https://your-authorized-host.example/images/front.jpg"

    image_urls:
      B0EXAMPLE:
        - "https://your-authorized-host.example/images/alternate.jpg"

## Behavior and safeguards

- Accepts HTTP(S) image URLs from public hosts; checks redirects and rejects private/local network destinations.
- Attempts every distinct configured image URL per ASIN; there is no 20-image URL cap. The downloader consumes URLs supplied in project YAML; it does not independently scrape Amazon product pages.
- Enforces a 20 MB download limit and 480 px minimum dimensions (matching the video agent's image-quality gate).
- Verifies the actual image format and decodability; normalizes accepted images to JPEG.
- Deduplicates exact copies and near-identical images within each ASIN folder, including against existing image assets.
- Saves as projects/<ASIN>/assets/product-image-NN.jpg; existing files are not overwritten. Newly downloaded files are committed back to the selected Git branch by the workflow.
- Writes image-download-report.json into the selected list/review project with saved, duplicate and rejected URLs.
- Invalid URLs are reported, not silently accepted.

Only provide image URLs for images you own or are authorized to reuse. A public URL does not automatically grant copyright permission. Do not assume Amazon or AliExpress listing images can be reused.
