"""Extract original UDP product JPEGs from verified PDF page 1, never a banner."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import pymupdf


def extract_photo(path):
    raw = path.read_bytes()
    with pymupdf.open(stream=raw, filetype='pdf') as doc:
        candidates = [item for item in doc[0].get_images(full=True)
                      if item[2] >= 200 and item[3] >= 150]
        if len(candidates) != 1:
            raise ValueError('Expected one product photograph on PDF page 1: ' + str(path))
        xref = candidates[0][0]
        photo = doc.extract_image(xref)
    if photo['ext'] not in ('jpeg', 'png'):
        raise ValueError('Unsupported extracted photograph type')
    return photo, {'page': 1, 'xref': xref,
                   'pdf_sha256': hashlib.sha256(raw).hexdigest(),
                   'image_sha256': hashlib.sha256(photo['image']).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    document = json.loads(args.catalog.read_text(encoding='utf-8-sig'))
    catalog = json.loads((args.snapshot/'catalog.json').read_text(encoding='utf-8'))
    pages = {p['product']: p for p in catalog['products']}
    photos = {}
    for series in ('UDP-200', 'UDP-300', 'UDP-400'):
        photo, proof = extract_photo(args.snapshot/pages[series]['localSpecification'])
        photos[series] = (photo, proof)
    updated = []
    for row in document['products']:
        if row['brand'] != 'MEANWELL' or row.get('family') not in photos:
            continue
        photo, proof = photos[row['family']]
        if row['source']['version'] != proof['pdf_sha256']:
            raise ValueError('PDF provenance differs from the model source')
        mime = 'image/jpeg' if photo['ext'] == 'jpeg' else 'image/png'
        row['imageUrl'] = 'data:' + mime + ';base64,' + base64.b64encode(photo['image']).decode('ascii')
        row['imageSource'] = 'official_specification_asset'
        row['imageScope'] = 'series'
        row['source']['image_extraction'] = proof
        updated.append(row['model'])
    if len(updated) != 9:
        raise ValueError('Expected nine verified UDP standard models')
    args.output.write_text(json.dumps(document, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(json.dumps({'updated_models': updated, 'product_images': 3, 'AI_used': False}))


if __name__ == '__main__':
    main()
