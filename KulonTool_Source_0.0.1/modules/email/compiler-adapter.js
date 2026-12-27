// Presentation-only guard. Python remains authoritative for identity, prices and permissions.
import { compileEmail } from './vendor/core/compiler.js';
import { builtinTemplates } from './vendor/core/templates.js';
import { salespeople } from './vendor/core/salespeople.js';

export function validatePreparedEmail(data) {
  if (!data || !builtinTemplates.some(t => t.id === data.templateId)) {
    throw new Error('Unknown template');
  }
  if (!salespeople.some(p => p.key === data.salespersonKey)) {
    throw new Error('Explicit mapped signature required');
  }
  if (!Array.isArray(data.products) || data.products.length > 8) {
    throw new Error('At most eight products');
  }
  const products = data.products.map(product => {
    for (const field of ['price', 'originalPrice']) {
      const value = product[field];
      if (value !== null && (value === undefined || typeof value === 'boolean' ||
          !['string', 'number'].includes(typeof value) || String(value).trim() === '' ||
          !Number.isFinite(Number(value)) || Number(value) <= 0)) {
        throw new Error(`Invalid ${field}`);
      }
    }
    if (typeof product.model !== 'string' || !product.model.trim()) throw new Error('Model required');
    if ('descriptionOverride' in product && (typeof product.descriptionOverride !== 'string' || product.descriptionOverride.length > 2000)) {
      throw new Error('Invalid product description');
    }
    return { ...product };
  });
  return { ...data, products };
}

export function compilePreparedEmail(data) {
  const prepared = validatePreparedEmail(data);
  const defaults = builtinTemplates.find(t => t.id === prepared.templateId).defaults || {};
  // Preserve explicit blank edits even when template defaults use legacy alias names.
  const aliases = [['fitReason', 'fit'], ['scenariosText', 'applications']];
  const base = { ...defaults };
  for (const [key, alias] of aliases) if (key in prepared) delete base[alias];
  return compileEmail({ ...base, ...prepared });
}
