"""Search vocabulary shared by discovery planners; no GUI or external calls."""
from core.country_codes import EN_BY_CODE
from modules.marketing.profiles import OPTIONS

INDUSTRIES = dict(zip([c for c, _ in OPTIONS['industries']], (
    'street public lighting', 'commercial indoor lighting', 'landscape lighting', 'signage display equipment',
    'LED lighting equipment', 'industrial automation control panels', 'medical equipment', 'solar engineering',
    'smart building home automation', 'electric vehicle equipment', 'industrial equipment')))
TYPES = {'producer': 'manufacturer', 'manufacturer': 'manufacturer', 'engineering_contractor': 'engineering contractor',
         'trader': 'trading company', 'retailer': 'retailer', 'technical_design_company': 'engineering design company',
         'dealer': 'dealer', 'distributor': 'distributor'}
REGIONS = dict(zip([c for c, _ in OPTIONS['regions']], (
    'North America', 'Europe', 'South America', 'Africa & Middle East', 'Asia', 'Oceania & Southeast Asia')))
# English search vocabulary for every selectable country. The ISO table in
# core.country_codes is the single source, so a new target country cannot end up
# with a missing search term.
COUNTRIES = {code: EN_BY_CODE.get(code, label) for code, label in OPTIONS['countries']}
LOCAL_INDUSTRIES = {
    'de': {'industrial_automation': 'Industrieautomation Schaltschrankbau', 'led_application': 'LED Beleuchtung'},
    'nl': {'industrial_automation': 'industriële automatisering besturingskasten', 'led_application': 'LED verlichting'},
}
LOCAL_TYPES = {
    'de': {'manufacturer': 'Hersteller', 'producer': 'Hersteller', 'engineering_contractor': 'Anlagenbau Ingenieurbüro',
           'trader': 'Handelsunternehmen', 'retailer': 'Einzelhandel', 'technical_design_company': 'Ingenieurbüro',
           'dealer': 'Fachhändler', 'distributor': 'Großhandel'},
    'nl': {'manufacturer': 'fabrikant', 'producer': 'fabrikant', 'engineering_contractor': 'installatiebedrijf',
           'trader': 'handelsonderneming', 'retailer': 'detailhandel', 'technical_design_company': 'ingenieursbureau',
           'dealer': 'dealer', 'distributor': 'groothandel'},
}


def country_en(value):
    """Return the English country name for a CRM country code / Chinese label / English name.

    Unknown values are returned unchanged (never invented). Used for email drafts
    and marketing copy so Chinese display labels from Fumamx never leak into emails.
    """
    text = str(value or '').strip()
    if not text:
        return text
    for code, label in OPTIONS['countries']:
        if text in (code, label, COUNTRIES.get(code)):
            return COUNTRIES[code]
    # Fall back to the full ISO table so destinations outside the main markets
    # ( Chile, Peru, ... ) also read as English instead of leaking Chinese.
    from core.country_codes import country_en_name
    return country_en_name(text)


def translate_country(text, value):
    """Replace a Chinese country label with its English name inside email copy.

    The prompt already carries the English market, but a model may still echo the
    Chinese label it read in the CRM record.  Only the customer's own country is
    replaced, so nothing else in the copy is touched.
    """
    label = str(value or '').strip()
    if not isinstance(text, str) or not label or not text:
        return text
    english = country_en(label)
    if not english or english == label:
        return text
    return text.replace(label, english)

