# Folio PDF converter

Folio converts multilingual case bundles into editable, page-referenced Markdown. It extracts embedded text with PDF.js and uses Tesseract.js for OCR. The browser processes your document locally. The app includes 13 OCR language packs.

## Run locally

From the repository root, start a static server with Python 3.

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory dist
```

Open [Folio on localhost](http://127.0.0.1:8000/), select **Load sample** or **Choose PDF**, choose the languages present in any scans, and select **Convert to Markdown**. Review names, numbers, and tables alongside the original pages before exporting. Keep the tab open until you have downloaded your edits.

The Markdown download includes the transcript. For charts and photos, enable **Visual references** and download the ZIP to include linked page images. Add any needed chart or photo descriptions during review.

## Files

- [Fictional sample PDF](dist/assets/sample-bundle.pdf)
- [Example Markdown transcript](examples/sample-case-bundle.md)
- [Example export with page images](examples/sample-case-bundle.zip)
- [Packaged application](downloads/Folio-project.zip)
