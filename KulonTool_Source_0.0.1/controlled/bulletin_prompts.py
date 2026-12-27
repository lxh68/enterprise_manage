"""Single source of truth for KULON bulletin prompts.

Two modes live here:

* ``background_prompt`` - the legacy mode. The AI paints decoration only; the logo,
  portrait, headings, labels and every business value are composed locally.
* ``poster_prompt`` - the current mode. The AI renders the whole finished poster,
  including the Chinese copy supplied by the operator's form. Only the real KULON
  logo and the real employee portrait are pasted locally into two reserved blank
  zones, because the artwork can neither reproduce the registered logo nor invent
  a real person's face.
"""

BASE = (
    'Create a portrait 4:5 background image for a premium B2B deal announcement poster. '
    'This is BACKGROUND ART ONLY. A separate program will add the real company logo, '
    'employee portrait, all headings, all field labels and every business value. '
    'Keep the middle and lower information areas light, calm and uncluttered so the '
    'overlaid portrait and business details remain readable. '
)

STYLES = {
    'editorial': (
        'Luxurious yet refined corporate celebration poster in China red, deep burgundy, '
        'champagne gold and cream. Premium metallic finish, soft golden glow, flowing '
        'silk curves and a gentle three-dimensional sense of depth, conveying the pride '
        'and celebration of an international trade company. '
        'Top area: a deep wine-red gradient with a faint silk texture and a soft golden '
        'halo, a narrow calm reserved strip near the top center for a logo, and one '
        'elegant golden arc below it. '
        'An upper empty band for a large metallic title, flanked by symmetric gold '
        'laurel branches; directly beneath it a narrow empty strip with a thin horizontal '
        'gold rule on each side, reserved for a subtitle. '
        'Middle international-trade scene blended smoothly into the red, never a hard '
        'collage: a translucent golden globe with world trade routes, curved flight '
        'paths and small glowing nodes on the left; on the right a large container '
        'ship, port cranes and a distant airliner under a warm golden-sunset glow with '
        'mild depth of field. '
        'In the center, a large circular empty frame with a double champagne-gold '
        'metallic border, its interior plain light ivory and completely empty, flanked '
        'by delicate gold laurel branches and a small gold ribbon at its base. '
        'Lower half: a broad cream ivory area joined from above by smooth red-and-gold '
        'curves, with a faint pearl sheen and soft golden light; three evenly spaced '
        'empty rows separated by thin gold rules, each with a small decorative gold '
        'line icon on the left and a wide clean blank space on the right. '
        'Near the bottom, a wide bright clean empty area reserved for a very large '
        'amount, with a small empty champagne-gold label strip above it, and a refined '
        'three-dimensional gold champion trophy with realistic metal reflections at '
        'the lower right. '
        'Bottom: layered deep-red silk curves and champagne-gold streams closing the '
        'poster, with a few fine golden light points and soft shadows. '
        'Elegant, polished, premium, with generous negative space and no confetti. '
    ),
    'heritage': (
        'Modern international business style inspired by a clean blue-and-white deal announcement. '
        'White to cool ivory upper field, deep navy #173A59 typography-safe contrast areas, '
        'very pale blue world-map silhouettes behind the future portrait area, '
        'and one restrained vermilion-red vertical or diagonal accent. '
        'Keep the middle information area predominantly white and quiet. '
        'Place a solid deep-navy geometric band across the bottom quarter, beginning '
        'around 74% of the height, for the deal value, '
        'with a small precise red corner accent. Crisp, global, confident and minimal. '
    ),
}

RESTRICTIONS = (
    'No text, letters, numbers, typography, logos, flags, watermarks, people, faces, '
    'portraits, products, currency symbols, fireworks, or glitter. Do not invent any '
    'business information. Every title, subtitle, label, name and value area must stay '
    'completely blank and mark-free so a program can place real text there later.'
)


def background_prompt(style):
    if style not in STYLES:
        raise ValueError('喜报风格无效')
    return BASE + STYLES[style] + RESTRICTIONS


# --- Whole-poster mode -------------------------------------------------------
# The operator's form values are rendered by the model itself, so the copy is
# passed verbatim and the two brand-critical assets stay reserved for本地叠加.
POSTER_BASE = (
    'Create ONE complete, finished, print-ready vertical poster, 4:5 portrait ratio, '
    'for a KULON international-trade deal announcement. The poster is delivered as a '
    'single image: art direction, typography and the supplied Chinese copy are all '
    'part of this one composition. Do not output a collage, a mockup, a frame around '
    'a frame, or several variants. '
)

POSTER_STYLES = {
    'editorial': (
        'Luxurious but restrained corporate celebration design in China red, deep '
        'burgundy, champagne gold and cream ivory, with a premium metallic finish, '
        'soft golden glow, flowing silk curves and gentle three-dimensional depth. '
        'Composition from top to bottom: '
        'a deep wine-red gradient field with a faint silk texture and a soft golden '
        'halo across the top third; '
        'a large metallic Chinese headline treated as the hero element, flanked by '
        'symmetric gold laurel branches; '
        'a slim subtitle line beneath it with a thin horizontal gold rule on each side; '
        'an international-trade scene blended smoothly into the red field, never a '
        'hard collage - a translucent golden globe with trade routes, curved flight '
        'paths and small glowing nodes on the left, and a container ship, port cranes '
        'and a distant airliner on the right under a warm golden-sunset glow with '
        'mild depth of field; '
        'a centered circular portrait frame with a double champagne-gold metallic '
        'ring, flanked by delicate gold laurel branches and a small gold ribbon at '
        'its base; '
        'a broad cream ivory lower half joined from above by smooth red-and-gold '
        'curves, with a faint pearl sheen, carrying three evenly spaced information '
        'rows separated by thin gold rules, each row showing a small decorative gold '
        'icon and its label on the left and the value on the right; '
        'a wide bright amount block with its label above and very large digits below; '
        'a refined three-dimensional gold champion trophy with realistic metal '
        'reflections at the lower right; '
        'and layered deep-red silk curves with champagne-gold streams and a few fine '
        'golden light points closing the bottom. '
        'Elegant, polished, premium, generous negative space, no confetti. '
    ),
    'heritage': (
        'Clean modern international business design inspired by a blue-and-white deal '
        'announcement: white to cool ivory upper field, deep navy #173A59 typography '
        'areas, very pale blue world-map silhouettes behind the portrait frame, and one '
        'restrained vermilion-red accent. The lower quarter carries a solid deep-navy '
        'geometric band for the deal amount with a small precise red corner accent. '
        'Crisp, global, confident and minimal. '
    ),
}

# Reserved blank zones: the real logo and the real portrait are pasted locally.
POSTER_RESERVED = (
    'Reserve two completely blank zones and put nothing inside them, only calm '
    'background: '
    '(1) a horizontal logo zone, centered horizontally, occupying roughly 28% of the '
    'width and the band between 5% and 11% of the height, absolutely clean; '
    '(2) one circular portrait frame, centered horizontally, its center at 39% of the '
    'height, its diameter 20% of the poster width, interior plain light ivory, ringed '
    'by a double champagne-gold border, containing no face, no silhouette, no icon, '
    'no initial and no texture. '
)

POSTER_TEXT_RULES = (
    'Render the following Chinese copy as real, crisp, correctly spelled typography, '
    'exactly character by character. Do not add, drop, translate, abbreviate or '
    'restate anything; do not invent extra slogans, sample data or decorative '
    'sentences. Reproduce the amount characters verbatim - same currency mark, same '
    'thousands separators, same two decimals, no rounding, no currency conversion, '
    'no unit words. Hierarchy: the headline is the largest element, the amount is the '
    'second largest, labels are small and calm. Keep every string inside the poster '
    'with generous margins. '
)

POSTER_RESTRICTIONS = (
    'No watermark, no signature, no QR code, no frame border around the whole poster, '
    'no people, faces, silhouettes or hands anywhere, no invented company name, no '
    'extra languages, no placeholder text such as XXX or Lorem, no repeated or '
    'duplicated copy, and no text at all inside the two reserved blank zones.'
)

COPY_TITLE = '喜报'
COPY_SUBTITLE = '热烈祝贺业务伙伴成功成交'
COPY_ROWS = (('姓名', 'name'), ('成交国家', 'country'), ('客户名称', 'customer'))
COPY_AMOUNT_LABEL = '成交金额'
COPY_FOOTER = 'KULON 成交播报'


def _clean(value, maximum):
    text = ' '.join(str(value or '').split())
    if not text or len(text) > maximum:
        raise ValueError('喜报文字为空或过长')
    if any(ord(char) < 32 for char in text):
        raise ValueError('喜报文字包含无效字符')
    return text


def poster_prompt(style, fields):
    """Whole-poster prompt carrying the operator's own copy verbatim."""
    if style not in POSTER_STYLES:
        raise ValueError('喜报风格无效')
    if not isinstance(fields, dict):
        raise ValueError('喜报内容无效')
    copy = [
        f'centered hero headline, largest element on the poster: "{COPY_TITLE}"',
        f'centered subtitle directly beneath the headline: "{COPY_SUBTITLE}"',
    ]
    for label, key in COPY_ROWS:
        copy.append(f'information row - left label "{label}", right value '
                    f'"{_clean(fields.get(key), 140)}"')
    copy.append(f'amount block - small label "{COPY_AMOUNT_LABEL}" above, and directly '
                f'below it the very large value "{_clean(fields.get("amount"), 24)}"')
    copy.append(f'bottom footer line, centered: "{COPY_FOOTER}"')
    return (POSTER_BASE + POSTER_STYLES[style] + POSTER_RESERVED + POSTER_TEXT_RULES
            + 'Copy to render, verbatim: ' + '; '.join(copy) + '. ' + POSTER_RESTRICTIONS)
