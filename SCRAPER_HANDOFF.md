# Free Research Engine → Affiliate Control Center handoff

Use the research engine built into this repository and GitHub Actions. No TinyFish account or paid scraping API is required. The engine runs in the cloud; it can search public pages, extract structured product metadata and image candidates, and prepare research outputs. It should never receive or request GitHub Actions secrets.

## Supported video types

- **Single-product review:** one product folder with `facts.yaml`.
- **Ranked list:** one list project folder with `list.yaml`, plus one product folder per item. Lists support 3–10 products, including the required 5, 7, and 10 product formats.
- **Comparison:** `compare.yaml` for 2–3 products.

## Required repository structure

### Single-product review

```text
projects/
  B0XXXXXXXX/
    facts.yaml
    assets/
      product-photo-01.jpg
      product-video-01.mp4
```

### Ranked list (example: Top 5)

```text
projects/
  TOP_5_CANDLE_WARMERS/
    list.yaml
  B0PRODUCT01/
    facts.yaml
    assets/
      product-photo-01.jpg
  B0PRODUCT02/
    facts.yaml
    assets/
      product-photo-01.jpg
  ... one product folder per listed ASIN
```

Each product ID in `list.yaml` must match a folder containing that product's `facts.yaml` and at least one usable media file. Product IDs must be unique.

## list.yaml example

```yaml
title: "Top 5 Candle Warmer Lamps"
category: "candle warmer lamps"
audience: "people who want to use jar candles without an open flame"
criteria: "Ranked using verified design, safety-feature, adjustability, timer, and usability information. This is an editorial ranking, not a hands-on test."
order: countdown
keywords:
  - candle warmer lamp
  - candle warmer with timer
products:
  - id: B0PRODUCT01
    label: "Best overall"
    best_for: "buyers who want adjustable brightness and a timer"
  - id: B0PRODUCT02
    label: "Best compact option"
    best_for: "smaller desks and side tables"
```

For 7 or 10 products, add exactly 7 or 10 product entries. Keep the intended ranking order in `products:`. The video presents the ranking as an editorial selection, never as a test result.

## facts.yaml example

```yaml
asin: B0PRODUCT01
product_name: "Exact product name"
brand: "Brand"
short_name: "Brand Model"
category: "candle warmer lamp"
audience: "people who use jar candles"
affiliate_url: "https://amzn.to/your-affiliate-link"
keywords:
  - candle warmer lamp
manufacturer_claims:
  - "Verified claim attributed to the manufacturer"
specs:
  - "Verified specification with source"
hands_on_notes: []
pros:
  - "Evidence-based product advantage"
cons:
  - "Verified limitation"
not_for:
  - "Buyer who needs a feature this product does not have"
sources:
  - "https://manufacturer.example/product-page"
  - "https://www.amazon.com/dp/B0PRODUCT01"
```

## Research and accuracy rules

1. Use the built-in `app.web_search` engine from GitHub Actions for permitted public research. It uses DuckDuckGo HTML by default, optional Brave Search if configured, guarded HTTP extraction, and Playwright only when enabled for sparse JavaScript pages. Respect site terms, rate limits, robots rules, and access controls. Never bypass CAPTCHA, login restrictions, paywalls, or anti-bot protections.
2. Verify the exact product identity and ASIN. Do not substitute a similar product or infer an ASIN from a search snippet.
3. Preserve source URLs for every material claim. Separate manufacturer claims from independently verified specifications.
4. Never invent sales volume, search volume, review sentiment, product testing, or hands-on experience. Mark unavailable or uncertain fields as unknown.
5. Do not fabricate `hands_on_notes`. Leave it empty unless the user supplies genuine observations from handling the product.
6. Do not put current prices, star ratings, review counts, shipping estimates, or sales counts into video narration facts. They change and the video agent blocks these claims.
7. Use the user's exact Amazon affiliate link. Do not create a tracking tag or replace it with a third-party cloaked link.
8. Do not scrape and reuse Amazon/AliExpress listing images or seller videos as if rights-cleared. Add only media the publisher owns or is authorized to use. A product folder without usable media will fail validation.
9. Keep product labels and `best_for` descriptions factual and specific. Do not claim a product was tested or is objectively best unless supported by real testing.
10. Do not overwrite unrelated projects or existing user edits. Use a new project folder name for a new video.

## Run the free research engine in GitHub Actions

The engine can be invoked from a workflow step or a cloud runner command:

```bash
python -m app.web_search --query "product category buying guide" --research
python -m app.web_search --url "https://www.amazon.com/dp/ASIN" --extract-product --render-js
```

Search results and product-page extraction are evidence-gathering inputs, not verified facts. Check the returned source URL, exact ASIN, product identity, image URL availability and reuse rights before adding facts to a project. If a marketplace blocks access, the engine reports the failure; it does not try to evade it.

## After the research output is committed

1. Open this repository's **Actions** tab.
2. Select **Generate Video from Project**.
3. Enter the project folder name (for example, `TOP_5_CANDLE_WARMERS` or the product ASIN).
4. Choose `all` to generate the script and render in one run. Choose `script` first if you want to review the narration before rendering.
5. Choose the voice and visual template, then run the workflow. The MP4, thumbnail, script, and review outputs are saved as a GitHub Actions artifact.

The scraper account only prepares the project files. GitHub Actions uses the secrets already stored in this repository; never paste those secrets into the scraper prompt or commit them to files.


## Automatic image downloads

Include image URLs in each product's `facts.yaml` under `image_urls`, or in the corresponding product entry in `list.yaml`. The workflow downloads, validates, normalizes and deduplicates them into `projects/<ASIN>/assets/` before rendering. See [IMAGE_ASSETS.md](IMAGE_ASSETS.md) for the supported configuration and safeguards. Only submit media URLs that Summer Section owns or is authorized to reuse.
