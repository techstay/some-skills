---
name: unsplash-images
description: >
  Search and download free high-resolution images from Unsplash (https://unsplash.com)
  via the official Unsplash API. Supports keyword search, orientation filtering,
  color filtering, interactive preview, and confirmed download to local output
  directory. Use when the user asks to find free images, search stock photos,
  download Unsplash pictures, or get free photography assets.
license: MIT
version: "1.0.0"
---

# Unsplash Images

Search and download free high-quality images from Unsplash via the official API. The tool supports keyword search with various filters, displays results with thumbnails and metadata, prompts for user confirmation, and downloads selected images to the local `output/` directory.

## Setup

Requires an Unsplash API access key:

1. Register a free account at <https://unsplash.com/developers> and create a demo application to obtain an `Access Key`.
2. Copy `scripts/.env.example` to `scripts/.env`.
3. Fill in `UNSPLASH_ACCESS_KEY`.
4. `.env` is gitignored and never committed.

Demo mode allows 50 requests per hour, which is sufficient for personal use.

## Quick Reference

```bash
cd skills/unsplash-images/scripts

# Search images by keyword (interactive mode by default)
uv run unsplash_images.py search "cat"
uv run unsplash_images.py search "landscape mountain"

# Search with orientation filter
uv run unsplash_images.py search "portrait" --orientation portrait
uv run unsplash_images.py search "wide wallpaper" --orientation landscape

# Search with color filter
uv run unsplash_images.py search "sunset" --color orange
uv run unsplash_images.py search "forest" --color green

# Specify number of results (default 5)
uv run unsplash_images.py search "coffee" --per-page 10

# Non-interactive: download first result directly
uv run unsplash_images.py search "dog" --no-interactive

# Download a specific photo by ID
uv run unsplash_images.py download "abc123def"

# Get a random photo
uv run unsplash_images.py random "nature"
```

---

## Subcommands & Options

### `search <query>`

Search Unsplash for photos matching the given keyword(s).

| Parameter / Option                   | Default         | Description                                                                                                                   |
| ------------------------------------ | --------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `query`                              | —               | Search keywords (positional, required)                                                                                        |
| `-o, --orientation`                  | —               | Filter by orientation: `landscape`, `portrait`, `squarish`                                                                    |
| `-c, --color`                        | —               | Filter by color: `black_and_white`, `black`, `white`, `yellow`, `orange`, `red`, `purple`, `magenta`, `green`, `teal`, `blue` |
| `-p, --per-page`                     | `5`             | Number of results to display (1-30)                                                                                           |
| `--page`                             | `1`             | Page number for pagination                                                                                                    |
| `-i, --interactive/--no-interactive` | `--interactive` | Interactive mode: display results and prompt for download selection                                                           |
| `--size`                             | `regular`       | Download size: `thumb`, `small`, `regular`, `full`, `raw`                                                                     |
| `-d, --output-dir`                   | `../output`     | Directory to save downloaded images                                                                                           |

In interactive mode, search results are displayed with:

- Index number
- Thumbnail URL and preview link
- Photographer name and Unsplash profile
- Image dimensions
- Description/alt text

You can then select images by index number to download, or enter `all` to download all results, or `q` to quit without downloading.

> **Non-TTY fallback:** when stdin is not a terminal (e.g. running from an AI agent or a script), interactive prompts are skipped automatically and results are listed without downloading — it never auto-downloads in this case. Pass `--no-interactive` explicitly to download the first result without prompting.

Rate limiting: demo API keys allow 50 requests/hour. When the limit is hit, the tool exits with a clear message showing the remaining quota instead of a raw HTTP error.

### `download <photo_id>`

Download a specific photo directly by its Unsplash ID.

| Parameter / Option | Default     | Description                                               |
| ------------------ | ----------- | --------------------------------------------------------- |
| `photo_id`         | —           | Unsplash photo ID (positional, required)                  |
| `--size`           | `regular`   | Download size: `thumb`, `small`, `regular`, `full`, `raw` |
| `-d, --output-dir` | `../output` | Directory to save the downloaded image                    |

### `random [query]`

Get one or more random photos, optionally filtered by search term.

| Parameter / Option                   | Default         | Description                                     |
| ------------------------------------ | --------------- | ----------------------------------------------- |
| `query`                              | —               | Optional search term to narrow random selection |
| `-o, --orientation`                  | —               | Filter by orientation                           |
| `-c, --count`                        | `1`             | Number of random photos to return (1-30)        |
| `--size`                             | `regular`       | Download size                                   |
| `-d, --output-dir`                   | `../output`     | Directory to save downloaded images             |
| `-i, --interactive/--no-interactive` | `--interactive` | Prompt before downloading                       |

---

## Output Format

### Search results display

```
[1] Photo by John Doe (@johndoe)
    Description: A cute cat sitting on a windowsill
    Dimensions: 6000x4000
    Preview: https://unsplash.com/photos/abc123
    Thumb: https://images.unsplash.com/photo-...?w=200

[2] Photo by Jane Smith (@janesmith)
    Description: ...
    ...
```

### Downloaded files

Downloaded images are saved to the output directory with the filename pattern:
`{query}_{photo_id}_{photographer_username}.jpg`

Each download also includes an attribution note printed to stdout to comply with Unsplash's API guidelines (photographer credit + link to the photo on Unsplash).

---

## API Guidelines Compliance

This tool follows the [Unsplash API Guidelines](https://help.unsplash.com/api-guidelines/unsplash-api-guidelines):

- Uses hotlinked image URLs for previews as required
- Triggers the download tracking endpoint when saving images
- Displays photographer attribution for all photos
- Does not cache or bulk-download images

When using downloaded images in public projects, you must provide proper credit to the photographer (e.g., "Photo by [Name] on Unsplash").
