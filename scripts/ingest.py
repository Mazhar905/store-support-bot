"""Build a tenant's knowledge index from the command line.

    python -m scripts.ingest umerstore            # crawl website + manual docs
    python -m scripts.ingest umerstore --manual   # reload manual docs only
    python -m scripts.ingest umerstore --search "delivery charges"
"""
import argparse
import json

from app.config import load_tenant
from app.rag.build import build_index, index_path
from app.rag.index import Index


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tenant")
    ap.add_argument("--manual", action="store_true", help="skip crawling; reload manual docs only")
    ap.add_argument("--search", help="test a query against the current index")
    a = ap.parse_args()
    if a.search:
        idx, _ = Index.load(index_path(a.tenant))
        for h in idx.search(a.search, k=6):
            print(f"{h.score:5.2f} [{h.chunk.section}/{h.chunk.origin}] {h.chunk.title}: {h.chunk.text[:140]!r}")
        return
    report = build_index(load_tenant(a.tenant), crawl=not a.manual)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
