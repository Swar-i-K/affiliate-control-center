# Automatic product image downloader

The Generate Video from Project workflow inspects configured Amazon.com product pages for accessible product images and direct MP4 videos, downloads configured image URLs, validates/deduplicates media, then commits newly downloaded assets and the report back into the repository.

## Configuration

For a single review, add the Amazon product page URL to projects/<ASIN>/facts.yaml:

    asin: B0EXAMPLE
    product_url: "https://www.amazon.com/dp/B0EXAMPLE"

For list/comparison projects, add product_url to each product item, or put it in that ASIN's facts.yaml. A project-level ASIN map is also supported:

    products:
      - id: B0EXAMPLE
        product_url: "https://www.amazon.com/dp/B0EXAMPLE"

    product_urls:
      B0EXAMPLE: "https://www.amazon.com/dp/B0EXAMPLE"

Image URLs can still be supplied as below. For a single review, put this in projects/<ASIN>/facts.yaml:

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
- Inspects only Amazon.com product pages and extracts media URLs visible in returned HTML source, including image tags/metadata and direct MP4 video references.
- Saves direct MP4 videos as projects/<ASIN>/assets/product-video-NN.mp4. Video downloads are capped at 250 MB, restricted to Amazon media hosts, checked for an MP4 container signature, and deduplicated by SHA-256.
- Amazon may block automated requests, omit media from returned source, or expose video through protected/segmented playback. Those cases are reported; this does not bypass login, CAPTCHA, DRM, or access controls. HLS/DASH streams are not downloaded.
- Attempts every distinct configured image URL per ASIN; there is no 20-image URL cap. Configured Amazon product URLs are inspected automatically. The downloader does not crawl search results or other sites.
- Enforces a 20 MB download limit and 480 px minimum dimensions (matching the video agent's image-quality gate).
- Verifies the actual image format and decodability; normalizes accepted images to JPEG.
- Deduplicates exact copies and near-identical images within each ASIN folder, including against existing image assets.
- Saves as projects/<ASIN>/assets/product-image-NN.jpg; existing files are not overwritten. Newly downloaded files are committed back to the selected Git branch by the workflow.
- Writes image-download-report.json into the selected list/review project with saved, duplicate and rejected URLs.
- Invalid URLs are reported, not silently accepted.

Only download or reuse media you have permission to use. Public accessibility does not automatically grant copyright permission.
