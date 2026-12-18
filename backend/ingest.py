"""
Run this whenever you add, remove, or change documents in data/docs/.

    python ingest.py

It wipes the existing collection and rebuilds it from scratch — simplest
correct behavior for a full CLI reindex. For adding a SINGLE new document
without rebuilding everything, use the /documents/upload API endpoint
instead (see the frontend's "Bibliothèque" tab), which calls the same
underlying chunking/embedding code via app/ingest_service.py.
"""
import sys
import time

from app.ingest_service import ingest_all


def main():
    print("Reindexing all documents (full rebuild)...")
    try:
        result = ingest_all()
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}")
        print("(If these are scanned/image-only PDFs, they need OCR first — "
              "plain text extraction won't find anything in a scanned page.)")
        sys.exit(1)

    print(f"\nDone. {result['files_indexed']} file(s), {result['chunks_indexed']} chunk(s) indexed.")
    print("Start the API with: uvicorn app.main:app --reload")


if __name__ == "__main__":
    start = time.time()
    main()
    print(f"Took {time.time() - start:.1f}s")
