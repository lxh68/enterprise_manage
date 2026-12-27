/**
 * KULON Marketing Email Engine - Schema & Normalizer
 * Standardized data contract for both Human UI input and AI Agent payloads.
 */

export function clean(value) {
  return value === undefined || value === null ? '' : String(value).trim();
}

/** Keep shortlists balanced: four across, then 3+2/3+3 or 4+3/4+4. */
export function groupProductRows(products) {
  const columns = products.length === 5 || products.length === 6 ? 3 : 4;
  const rows = [];
  for (let i = 0; i < products.length; i += columns) rows.push(products.slice(i, i + columns));
  return rows;
}

/**
 * Normalizes any raw payload into a strictly-typed, predictable EmailData structure.
 * @param {Object} raw
 * @returns {Object} normalized EmailData
 */
function knownPrice(value) {
  if (value === null || value === undefined || typeof value === 'boolean' || String(value).trim() === '') return null;
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? number : null;
}

export function normalizeEmailData(raw = {}) {
  const clientRaw = raw.client || {};
  const contentRaw = raw.content || {};
  const heroRaw = contentRaw.hero || {};
  const ctaRaw = contentRaw.cta || {};

  // 1. Client profile
  const client = {
    company: clean(clientRaw.company || raw.company),
    contact: clean(clientRaw.contact || raw.contact),
    market: clean(clientRaw.market || raw.market),
    previousContactCount: Math.max(0, parseInt(clientRaw.previousContactCount ?? raw.previousContactCount, 10) || 0),
  };

  // 2. Email Subject & Next Step
  const subject = clean(contentRaw.subject || raw.subject);
  const nextStep = clean(contentRaw.nextStep || raw.nextStep);

  // 3. Hero section
  const hero = {
    title: clean(heroRaw.title || raw.hero?.title || raw.heroTitle),
    highlight: clean(heroRaw.highlight || raw.hero?.highlight || raw.heroHighlight),
    description: clean(heroRaw.description || raw.hero?.description || raw.heroDescription),
    assetBaseUrl: clean(heroRaw.assetBaseUrl || raw.hero?.assetBaseUrl || raw.assetBaseUrl),
  };

  // 4. Copywriting sections
  const intro = clean(contentRaw.intro || raw.intro);
  const fitReason = clean(contentRaw.fitReason || raw.fitReason || raw.fit);
  const closing = clean(contentRaw.closing || raw.closing);

  // 5. Call to action
  const cta = {
    label: clean(ctaRaw.label || raw.cta?.label || raw.ctaLabel || raw.ctaText),
    url: clean(ctaRaw.url || raw.cta?.url || raw.ctaUrl),
  };

  // 6. Scenarios (structured cards)
  let scenarios = [];
  if (Array.isArray(contentRaw.scenarios || raw.scenarios)) {
    scenarios = (contentRaw.scenarios || raw.scenarios)
      .map((item) => ({
        tag: clean(item.tag || item[0] || 'Application fit'),
        headline: clean(item.headline || item[1] || item.tag || ''),
        detail: clean(item.detail || item.slice?.(2)?.join(' | ') || ''),
      }))
      .filter((s) => s.tag || s.headline);
  } else if (typeof (contentRaw.scenariosText || raw.scenariosText || raw.applications || raw.scenarios) === 'string') {
    const rawText = clean(contentRaw.scenariosText || raw.scenariosText || raw.applications || raw.scenarios);
    if (rawText) {
      scenarios = rawText
        .split('\n')
        .map((line) => line.split('|').map(clean))
        .filter((parts) => parts.some(Boolean))
        .slice(0, 3)
        .map((parts) => {
          const tag = clean(parts[0]);
          const rest = clean(parts[1] || '');
          const extra = parts.slice(2).map(clean).filter(Boolean).join(' | ');
          if (!tag && !rest) return null;
          if (extra) {
            return { tag: tag || 'Application fit', headline: rest || tag, detail: extra };
          }
          if (rest) {
            const dotIndex = rest.indexOf('.');
            if (dotIndex > 0 && dotIndex < rest.length - 1 && dotIndex < 40) {
              return {
                tag: tag || 'Application fit',
                headline: rest.slice(0, dotIndex).trim(),
                detail: rest.slice(dotIndex + 1).trim(),
              };
            }
            return { tag: tag || 'Application fit', headline: rest, detail: '' };
          }
          return { tag: tag || 'Application fit', headline: tag, detail: '' };
        })
        .filter(Boolean);
    }
  }

  // 7. Products shortlist
  const products = (Array.isArray(raw.products) ? raw.products : []).map((prod) => {
    const origPrice = prod.originalPrice === undefined ? knownPrice(prod.price) : knownPrice(prod.originalPrice);
    const customPrice = prod.price === undefined ? origPrice : knownPrice(prod.price);

    return {
      model: clean(prod.model),
      ...(prod.descriptionOverride !== undefined ? { descriptionOverride: clean(prod.descriptionOverride) } : {}),
      family: clean(prod.family),
      category: clean(prod.category) || 'Power supply',
      price: customPrice,
      originalPrice: origPrice,
      currency: clean(prod.currency) || 'USD',
      availability: clean(prod.availability) || 'In Stock',
      imageUrl: clean(prod.imageUrl),
      imageSource: clean(prod.imageSource),
      highlights: (Array.isArray(prod.highlights) ? prod.highlights : []).map(clean).filter(Boolean).slice(0, 6),
      quoteDate: clean(prod.quoteDate),
    };
  }).filter((p) => p.model);

  // 8. Salesperson identifier
  const salespersonKey = clean(raw.salespersonKey || raw.salesperson || 'Brown');

  // 9. Template identifier (for future template switching)
  const templateId = clean(raw.templateId || 'classic-brand');

  return {
    templateId,
    compatibilityMode: raw.compatibilityMode === true,
    client,
    subject,
    nextStep,
    hero,
    intro,
    scenarios,
    fitReason,
    closing,
    cta,
    products,
    salespersonKey,
  };
}
