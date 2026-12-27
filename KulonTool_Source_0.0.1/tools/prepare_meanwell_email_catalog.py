"""Write a new reference snapshot; never update either source or the KULON library."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modules.email.meanwell_projection import project_meanwell


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--official-date', required=True)
    parser.add_argument('--quote-date', required=True)
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    if output == source or output.is_relative_to(source):
        parser.error('output must be outside the source tree')
    raw, report = project_meanwell((source/'meanwell-official-catalog-2026-10-16/models.json').read_bytes(),
        (source/'meanwell-official-catalog-2026-10-16/catalog.json').read_bytes(),
        (source/'data/products.json').read_bytes(), official_date=args.official_date, quote_date=args.quote_date)
    output.mkdir(parents=True, exist_ok=False)
    (output/'catalog.json').write_bytes(raw)
    (output/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'output': str(output), 'counts': report['counts'], 'review_items': len(report['reviews']),
                      'catalog_version': report['catalog_version']}))


if __name__ == '__main__':
    main()
