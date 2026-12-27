/**
 * KULON Marketing Email Engine - Headless Email Compiler
 * Pure function: EmailData -> { html, plainText, subject }
 * Works seamlessly in both Node.js (backend/agent) and browser (frontend UI).
 */

import { clean, normalizeEmailData, groupProductRows } from './schema.js';
import { findSalesperson, signatureAssets } from './salespeople.js';
import { renderMedicalEmail } from './medical-template.js';
import { renderDinRailEmail } from './din-rail-template.js';
import { renderAdaptorEmail } from './adaptor-template.js';
import { renderChargerEmail } from './charger-template.js';
import { renderEnclosedEmail } from './enclosed-template.js';
import { renderOutdoorLedEmail } from './outdoor-led-template.js';
import { renderIndoorLedEmail } from './indoor-led-template.js';
import { renderPcbEmail } from './pcb-template.js';
import { renderDisplayEmail } from './display-template.js';
import { renderGrowLightEmail } from './grow-light-template.js';
import { renderSignageEmail } from './signage-template.js';
import { renderSecurityPowerEmail } from './security-power-template.js';
import { renderKnxEmail } from './knx-template.js';
import { renderInverterEmail } from './inverter-template.js';
import { renderRainproofEmail } from './rainproof-template.js';
import { applyEmailTableDefaults } from './email-compat.js';
import { compatibleSignature } from './compatible-signature.js';

const campaignRenderers = new Map([
  ['medical-power', renderMedicalEmail],
  ['din-rail-power', renderDinRailEmail],
  ['adaptor-power', renderAdaptorEmail],
  ['charger-power', renderChargerEmail],
  ['enclosed-power', renderEnclosedEmail],
  ['high-bay-power', renderOutdoorLedEmail],
  ['outdoor-led-power', renderOutdoorLedEmail],
  ['indoor-led-power', renderIndoorLedEmail],
  ['pcb-power', renderPcbEmail],
  ['display-power', renderDisplayEmail],
  ['grow-light-power', renderGrowLightEmail],
  ['led-signage-power', renderSignageEmail],
  ['security-power', renderSecurityPowerEmail],
  ['knx-power', renderKnxEmail],
  ['inverter-power', renderInverterEmail],
  ['rainproof-power', renderRainproofEmail],
]);

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function escapeAttribute(value) {
  return escapeHtml(value).replace(/`/g, '&#96;');
}

// Quantity-based pricing: the catalog value is the floor of the range, the top is
// 20% above it. Any product without a usable price stays "Price on request".
export const QUANTITY_NOTE = 'Price depends on quantity';

function usablePrice(product) {
  if (product.price === null || product.price === undefined || product.price === '') return null;
  const price = Number(product.price);
  return Number.isFinite(price) && price > 0 ? price : null;
}

export function formatPrice(product) {
  const price = usablePrice(product);
  if (price === null) return 'Price on request';
  const high = Math.round(price * 1.2 * 100) / 100;
  return `${escapeHtml(product.currency || 'USD')} (${price.toFixed(2)}~${high.toFixed(2)})/PC`;
}

export function priceNote(product) {
  return usablePrice(product) === null ? '' : QUANTITY_NOTE;
}

export function isPriceModified(product) {
  const orig = Number.isFinite(Number(product.originalPrice)) ? Number(product.originalPrice) : null;
  const curr = Number.isFinite(Number(product.price)) ? Number(product.price) : null;
  if (orig === null && curr === null) return false;
  if (orig === null || curr === null) return true;
  return Math.abs(orig - curr) > 0.0001;
}

export function formatOriginalPriceText(price, currency = 'USD') {
  if (price === undefined || price === null || price === '' || !Number.isFinite(Number(price))) return '无原价';
  return `${currency} ${Number(price).toFixed(2)}`;
}

export function productFitCopy(product) {
  if (product.descriptionOverride !== undefined) return clean(product.descriptionOverride);
  const category = clean(product.category) || 'Power supply';
  if (/DIN/i.test(category)) return 'For control panels, monitoring cabinets and auxiliary circuits where DIN-rail mounting is easier.';
  if (/Enclosed/i.test(category)) return 'For auxiliary loads, cabinet power and project equipment where enclosed construction is preferred.';
  if (/LED/i.test(category)) return 'For lighting projects where a stable LED driver option needs to be reviewed with the fixture requirement.';
  if (/Adapter/i.test(category)) return 'For finished equipment or external power applications where adapter format is preferred.';
  if (/PCB|open/i.test(category)) return 'For compact equipment and internal integration where board-level power needs to be checked.';
  if (/UPS|backup/i.test(category)) return 'For backup power, battery-related equipment and service support applications.';
  return 'For project sourcing where model, output, price and availability need to be checked together.';
}

export function paragraphs(value) {
  return clean(value)
    .split(/\n{2,}/)
    .map((part) => clean(part).replace(/\n/g, ' '))
    .filter(Boolean)
    .map((part) => `<p style="margin:0 0 16px 0; color:#263940; font-size:16px; line-height:26px;">${escapeHtml(part)}</p>`)
    .join('');
}

export function greeting(contact, company) {
  const c = clean(contact);
  const comp = clean(company);
  if (c) return `Dear ${c},`;
  if (comp) return `Dear ${comp} Team,`;
  return 'Dear Team,';
}

export function previousContactText(count) {
  const num = Math.max(0, parseInt(count, 10) || 0);
  if (!num) return 'First contact';
  if (num === 1) return '1 note shared';
  return `${num} notes shared`;
}

export function salespersonSignatureHtml(person, { contentWidth = 600, padding = 20 } = {}) {
  const p = person || findSalesperson('Brown');
  const phoneLine = p.phone ? `<div style="margin: 0; line-height: 20px; white-space: nowrap;"><span style="color: #555555;">Whatsapp/Wechat: </span><span style="color: #2ba64b;">${escapeHtml(p.phone)}</span></div>` : '';

  const signatureHtml = `<div style="margin: 0; padding: 0;">
    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="${600 + padding * 2}" style="width: ${600 + padding * 2}px; border-collapse: collapse; font-family: Calibri, Arial, sans-serif;">
      <tbody>
        <tr>
          <td style="padding: ${padding}px; width: 600px;">
            <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="600" height="280" background="${signatureAssets.backgroundUrl}" style="width: 600px; height: 280px; border-collapse: collapse; background-color: #ffffff; background-image: url('${signatureAssets.backgroundUrl}'); background-repeat: no-repeat; background-position: 0 0; background-size: 600px 280px;">
              <tbody>
                <tr style="height: 106px;">
                  <td colspan="2" style="height: 106px; padding: 0; vertical-align: top;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="360" style="width: 360px; border-collapse: collapse;">
                      <tbody>
                        <tr>
                          <td width="48" style="width: 48px; padding: 0;">&nbsp;</td>
                          <td width="90" style="width: 90px; padding: 15px 0 0; vertical-align: top;"><img src="${escapeAttribute(p.avatar)}" width="90" height="90" alt="${escapeAttribute(p.avatarAlt || p.name)}" style="display: block; width: 90px; height: 90px; border: 0;"></td>
                          <td width="22" style="width: 22px; padding: 0;">&nbsp;</td>
                          <td width="200" style="width: 200px; padding: 40px 0 0; vertical-align: top; color: #373737;">
                            <div style="font-size: 21px; line-height: 25px; font-weight: bold; white-space: nowrap;">${escapeHtml(p.name)}</div>
                            <div style="margin-top: 4px; font-size: 14px; line-height: 18px; white-space: nowrap;">${escapeHtml(p.title)}</div>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </td>
                  <td rowspan="2" width="232" height="212" style="width: 232px; height: 212px; padding: 0; vertical-align: top;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="232" height="212" style="width: 232px; height: 212px; border-collapse: collapse;">
                      <tbody>
                        <tr><td height="89" style="height: 89px; padding: 0; font-size: 1px; line-height: 1px;">&nbsp;</td></tr>
                        <tr>
                          <td height="123" style="height: 123px; padding: 0; vertical-align: top;">
                            <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="209" style="width: 209px; margin-left: 2px; border-collapse: collapse;">
                              <tbody>
                                <tr height="23">
                                  <td width="21" height="21" style="width: 21px; height: 21px; border: 1px solid #27a53c; color: #27a53c; font-family: Arial, sans-serif; font-size: 19px; line-height: 21px; font-weight: bold; text-align: center;">f</td>
                                  <td width="4" style="width: 4px; font-size: 1px; line-height: 1px;">&nbsp;</td>
                                  <td width="180" style="width: 180px; padding: 0; vertical-align: middle;">
                                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="180" height="16" style="width: 180px; height: 16px; border-collapse: collapse; background-color: #27a53c; border-radius: 9px;">
                                      <tr>
                                        <td style="padding-left: 9px; white-space: nowrap;"><a href="https://www.facebook.com/KulonSMPS" target="_blank" rel="noopener" style="color: #ffffff; font-family: Arial, sans-serif; font-size: 8px; line-height: 16px; font-weight: bold; text-decoration: none;">facebook.com/KulonSMPS</a></td>
                                        <td width="18" style="width: 18px; padding-right: 1px; text-align: center;"><a href="https://www.facebook.com/KulonSMPS" target="_blank" rel="noopener" style="display: block; width: 14px; height: 14px; background-color: #ffffff; border-radius: 8px; color: #27a53c; font-family: Arial, sans-serif; font-size: 9px; line-height: 14px; text-decoration: none;">&#8599;</a></td>
                                      </tr>
                                    </table>
                                  </td>
                                </tr>
                                <tr><td colspan="3" height="4" style="height: 4px; font-size: 1px; line-height: 1px;">&nbsp;</td></tr>
                                <tr height="23">
                                  <td width="21" height="21" style="width: 21px; height: 21px; border: 1px solid #27a53c; color: #27a53c; font-family: Arial, sans-serif; font-size: 13px; line-height: 21px; font-weight: bold; text-align: center;">in</td>
                                  <td width="4" style="width: 4px; font-size: 1px; line-height: 1px;">&nbsp;</td>
                                  <td width="180" style="width: 180px; padding: 0; vertical-align: middle;">
                                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="180" height="16" style="width: 180px; height: 16px; border-collapse: collapse; background-color: #27a53c; border-radius: 9px;">
                                      <tr>
                                        <td style="padding-left: 9px; white-space: nowrap;"><a href="https://www.linkedin.com/company/kulon" target="_blank" rel="noopener" style="color: #ffffff; font-family: Arial, sans-serif; font-size: 8px; line-height: 16px; font-weight: bold; text-decoration: none;">linkedin.com/company/kulon</a></td>
                                        <td width="18" style="width: 18px; padding-right: 1px; text-align: center;"><a href="https://www.linkedin.com/company/kulon" target="_blank" rel="noopener" style="display: block; width: 14px; height: 14px; background-color: #ffffff; border-radius: 8px; color: #27a53c; font-family: Arial, sans-serif; font-size: 9px; line-height: 14px; text-decoration: none;">&#8599;</a></td>
                                      </tr>
                                    </table>
                                  </td>
                                </tr>
                                <tr><td colspan="3" height="4" style="height: 4px; font-size: 1px; line-height: 1px;">&nbsp;</td></tr>
                                <tr height="23">
                                  <td width="21" height="21" style="width: 21px; height: 21px; border: 1px solid #27a53c; color: #27a53c; font-family: Arial, sans-serif; font-size: 8px; line-height: 9px; font-weight: bold; text-align: center;">You<br>Tube</td>
                                  <td width="4" style="width: 4px; font-size: 1px; line-height: 1px;">&nbsp;</td>
                                  <td width="180" style="width: 180px; padding: 0; vertical-align: middle;">
                                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="180" height="16" style="width: 180px; height: 16px; border-collapse: collapse; background-color: #27a53c; border-radius: 9px;">
                                      <tr>
                                        <td style="padding-left: 9px; white-space: nowrap;"><a href="https://www.youtube.com/@MEANWELL-KULON" target="_blank" rel="noopener" style="color: #ffffff; font-family: Arial, sans-serif; font-size: 8px; line-height: 16px; font-weight: bold; text-decoration: none;">youtube.com/@MEANWELL-KULON</a></td>
                                        <td width="18" style="width: 18px; padding-right: 1px; text-align: center;"><a href="https://www.youtube.com/@MEANWELL-KULON" target="_blank" rel="noopener" style="display: block; width: 14px; height: 14px; background-color: #ffffff; border-radius: 8px; color: #27a53c; font-family: Arial, sans-serif; font-size: 9px; line-height: 14px; text-decoration: none;">&#8599;</a></td>
                                      </tr>
                                    </table>
                                  </td>
                                </tr>
                                <tr><td colspan="3" height="4" style="height: 4px; font-size: 1px; line-height: 1px;">&nbsp;</td></tr>
                                <tr><td colspan="3" style="padding: 0;"><img src="${signatureAssets.kulonLogo}" width="209" height="19" alt="Hangzhou Kulon Electronics Co., Ltd." style="display: block; width: 209px; height: 19px; border: 0;"></td></tr>
                              </tbody>
                            </table>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </td>
                </tr>
                <tr style="height: 106px;">
                  <td width="278" style="width: 278px; height: 106px; padding: 0; vertical-align: top;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="278" style="width: 278px; border-collapse: collapse;">
                      <tbody>
                        <tr>
                          <td width="43" style="width: 43px; padding: 0;">&nbsp;</td>
                          <td style="padding: 0; color: #555555; font-size: 13px;">
                            ${phoneLine}
                            <div style="margin: 0; line-height: 20px; white-space: nowrap;"><span style="color: #555555;">E-mail: </span><span style="color: #2ba64b;"><a href="mailto:${escapeAttribute(p.email)}" target="_blank" rel="noopener" style="color: #2ba64b; text-decoration: none;">${escapeHtml(p.email)}</a></span></div>
                            <div style="margin: 0; line-height: 20px; white-space: nowrap;"><span style="color: #555555;">Website: </span><span style="color: #2ba64b;"><a href="https://www.meanwell-led.com/" target="_blank" rel="noopener" style="color: #2ba64b; text-decoration: none;">www.meanwell-led.com</a></span></div>
                            <div style="margin: 0; line-height: 20px; white-space: nowrap;"><span style="color: #555555;">Website: </span><span style="color: #2ba64b;"><a href="https://www.meanwell-smps.com/" target="_blank" rel="noopener" style="color: #2ba64b; text-decoration: none;">www.meanwell-smps.com</a></span></div>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </td>
                  <td width="90" style="width: 90px; height: 106px; padding: 0; vertical-align: top; text-align: center;"><a href="${escapeAttribute(p.wecomUrl)}" target="_blank" rel="noopener" style="display: block; text-decoration: none;"><img src="${escapeAttribute(p.qrUrl)}" width="68" height="68" alt="${escapeAttribute(p.qrAlt)}" style="display: block; width: 68px; height: 68px; margin: 3px auto 0; border: 0;"></a></td>
                </tr>
                <tr style="height: 68px;"><td colspan="3" style="height: 68px; padding: 0; font-size: 1px; line-height: 1px;">&nbsp;</td></tr>
              </tbody>
            </table>
          </td>
        </tr>
      </tbody>
    </table>
  </div><div style="height: 16px; line-height: 16px; font-size: 1px;">&nbsp;</div>`;
  // Scale every signature dimension together so artwork and overlaid contact
  // details stay aligned. Keep the classic template's original size by default.
  if (contentWidth === 600) return signatureHtml;
  const scale = contentWidth / 600;
  return signatureHtml
    .replace(/\b(\d+(?:\.\d+)?)px\b/g, (_, value) => `${Number((Number(value) * scale).toFixed(2))}px`)
    .replace(/\b(width|height)="(\d+)"/g, (_, attr, value) => `${attr}="${Math.round(Number(value) * scale)}"`);
}

function renderScenarioCards(scenarios) {
  if (!scenarios || !scenarios.length) return '';
  const count = scenarios.length;
  const cardWidth = count === 3 ? '32%' : count === 2 ? '49%' : '100%';

  const cells = scenarios.map((card, index) => {
    const isLast = index === count - 1;
    const spacer = !isLast ? '<td width="2%" style="width:2%; font-size:1px; line-height:1px;">&nbsp;</td>' : '';
    return `<td width="${cardWidth}" valign="top" style="width:${cardWidth}; vertical-align:top; border:1px solid #dce8e9; background:#f8fbfb; padding:18px 16px;">
      <div style="font-size:11px; line-height:15px; color:#2ea85e; font-weight:800; text-transform:uppercase;">${escapeHtml(card.tag)}</div>
      <div style="padding-top:8px; color:#0d3640; font-size:16px; line-height:22px; font-weight:800;">${escapeHtml(card.headline)}</div>
      ${card.detail ? `<div style="padding-top:8px; color:#536970; font-size:13px; line-height:20px;">${escapeHtml(card.detail)}</div>` : ''}
    </td>${spacer}`;
  }).join('');

  return `<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="width:100%; border-collapse:separate; border-spacing:0; margin:24px 0;">
    <tr>${cells}</tr>
  </table>`;
}

function renderProductCards(products) {
  if (!products || !products.length) {
    return `<tr>
      <td style="padding:22px; color:#536970; background:#f8fbfb; border:1px dashed #b7cbd0; font-size:14px; line-height:22px; text-align:center;">
        尚未选择推荐产品。可在编辑面板中选择产品加入邮件。
      </td>
    </tr>`;
  }

  return groupProductRows(products.slice(0, 8)).map((row) => {
    const width = (100 / row.length).toFixed(2);
    const compact = row.length === 4;
    const imageWidth = Math.min(230, Math.floor(648 / row.length) - 32);
    const imageHeight = compact ? 104 : 144;
    return `<tr><td style="padding:0;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;table-layout:fixed;border-collapse:collapse;"><tr data-product-row="${row.length}">${row.map((product) => `<td width="${width}%" valign="top" style="padding:0 4px 12px;vertical-align:top;">
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" data-product-card="true" style="width:100%;table-layout:fixed;border-collapse:collapse;border:1px solid #d6e3e5;background:#ffffff;">
        <tr><td align="center" valign="middle" height="${imageHeight}" style="height:${imageHeight}px;padding:8px;background:#f3f7f7;text-align:center;">
          ${product.imageUrl ? `<img src="${escapeAttribute(product.imageUrl)}" width="${imageWidth}" alt="MEAN WELL ${escapeAttribute(product.model)}" style="display:block;width:auto;height:auto;max-width:${imageWidth}px;max-height:${imageHeight}px;margin:0 auto;border:0;">` : `<div style="color:#6c7c82;font-size:12px;line-height:18px;overflow-wrap:anywhere;">${escapeHtml(product.model)}<br>Product image unavailable</div>`}
        </td></tr>
        <tr><td valign="top" data-product-copy="true" style="padding:12px 10px;vertical-align:top;background:#ffffff;overflow-wrap:anywhere;word-break:break-word;">
          <div style="font-size:11px;line-height:15px;color:#6c7c82;font-weight:800;text-transform:uppercase;">${escapeHtml(product.category)}</div>
          <div style="padding-top:6px;color:#082f39;font-size:${compact ? 15 : 20}px;line-height:24px;font-weight:800;">${escapeHtml(product.model)}</div>
          <div style="padding-top:6px;color:#118f42;font-size:${compact ? 11 : 12}px;line-height:${compact ? 16 : 18}px;font-weight:800;">${formatPrice(product)}</div>
          ${priceNote(product) ? `<div style="padding-top:2px;color:#6c7c82;font-size:11px;line-height:16px;">${priceNote(product)}</div>` : ''}
          <div style="padding-top:6px;color:#465b62;font-size:${compact ? 12 : 14}px;line-height:20px;">${escapeHtml(productFitCopy(product))}</div>
        </td></tr>
      </table>
    </td>`).join('')}</tr></table></td></tr>`;
  }).join('');
}

/**
 * Main compilation entry point.
 * @param {Object} rawData Raw or partial EmailData payload
 * @returns {{ html: string, plainText: string, subject: string, data: Object }}
 */
export function compileEmail(rawData = {}) {
  const data = normalizeEmailData(rawData);
  const campaignRenderer = campaignRenderers.get(data.templateId);
  const company = data.client.company;
  const market = data.client.market;
  const person = findSalesperson(data.salespersonKey);

  const finalSubject = data.subject || (company ? `MEAN WELL shortlist for ${company}` : 'MEAN WELL shortlist');
  const mailtoSubject = encodeURIComponent(finalSubject);
  const followUpLabel = company ? `Focused follow-up for ${escapeHtml(company)}` : 'Focused follow-up';

  let heroHeadingHtml = '';
  if (data.hero.title && data.hero.highlight) {
    heroHeadingHtml = `<h1 style="margin:14px 0 12px 0; color:#ffffff; font-size:31px; line-height:38px; font-weight:800; letter-spacing:0;">${escapeHtml(data.hero.title)}<br><span style="color:#73e88e;">${escapeHtml(data.hero.highlight)}</span></h1>`;
  } else if (data.hero.title) {
    heroHeadingHtml = `<h1 style="margin:14px 0 12px 0; color:#ffffff; font-size:31px; line-height:38px; font-weight:800; letter-spacing:0;">${escapeHtml(data.hero.title)}</h1>`;
  } else if (data.hero.highlight) {
    heroHeadingHtml = `<h1 style="margin:14px 0 12px 0; color:#73e88e; font-size:31px; line-height:38px; font-weight:800; letter-spacing:0;">${escapeHtml(data.hero.highlight)}</h1>`;
  }

  const marketSubtitle = market
    ? `A practical shortlist for ${escapeHtml(market)} applications, project sourcing and repeat enquiries.`
    : 'A practical shortlist for project sourcing, applications and repeat enquiries.';

  const nextStepHtml = data.nextStep ? `
    <div style="font-size:11px; line-height:15px; color:#9fc2cb; text-transform:uppercase; margin-top:14px;">Next step</div>
    <div style="padding-top:7px; font-size:18px; line-height:22px; color:#ffffff; font-weight:800;">${escapeHtml(data.nextStep)}</div>
  ` : '';

  const introParagraphs = paragraphs(data.intro);
  const scenariosHtml = renderScenarioCards(data.scenarios);
  const shortlistHeading = company ? `A compact shortlist for ${escapeHtml(company)}` : 'A compact product shortlist';

  const fitHeading = company ? `Why this may fit ${escapeHtml(company)}` : 'Why this solution fits';
  const fitBoxHtml = data.fitReason ? `
    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="width:100%; border-collapse:collapse; background:#07344b; margin-bottom:20px;">
      <tr>
        <td style="padding:24px 26px;">
          <div style="color:#8af5a7; font-size:12px; line-height:16px; font-weight:800; text-transform:uppercase;">${escapeHtml(fitHeading)}</div>
          <p style="margin:10px 0 0 0; color:#ffffff; font-size:16px; line-height:26px;">${escapeHtml(data.fitReason)}</p>
        </td>
      </tr>
    </table>` : '';

  const closingHtml = data.closing ? `
    <p style="margin:${fitBoxHtml ? '22px' : '0'} 0 22px 0; color:#263940; font-size:16px; line-height:26px;">${escapeHtml(data.closing)}</p>
  ` : '';

  const recipientEmail = (person && person.email) ? person.email.trim() : 'sales@kulon.com';
  const ctaHref = data.cta.url || `mailto:${escapeAttribute(recipientEmail)}?subject=${mailtoSubject}`;

  const ctaHtml = data.cta.label ? `
    <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;">
      <tr>
        <td style="background:#2fbf68;">
          <a href="${ctaHref}" style="display:inline-block; padding:13px 22px; color:#ffffff; text-decoration:none; font-size:15px; line-height:20px; font-weight:800;">${escapeHtml(data.cta.label)}</a>
        </td>
      </tr>
    </table>` : '';

  const bottomSectionContent = [fitBoxHtml, closingHtml, ctaHtml].filter(Boolean).join('');
  const bottomSectionRow = bottomSectionContent ? `
    <tr>
      <td style="padding:22px 38px 26px 38px; background:#ffffff;">
        ${bottomSectionContent}
      </td>
    </tr>` : '';

  const html = `<table id="email-content" role="presentation" cellpadding="0" cellspacing="0" border="0" width="720" style="width:720px; max-width:720px; border-collapse:collapse; background:#ffffff; font-family:Arial, Helvetica, sans-serif; color:#10242b;">
    <tr>
      <td style="padding:0; background:#ffffff;">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="width:100%; border-collapse:collapse;">
          <tr>
            <td width="50%" style="padding:22px 36px 16px 36px; vertical-align:middle;">
              <img src="${signatureAssets.brandLogo}" width="190" alt="MEAN WELL KULON" style="display:block; width:190px; max-width:190px; height:auto; border:0;">
              <div style="padding-top:6px; font-size:11px; line-height:15px; color:#49616a; font-weight:700;">MEAN WELL Global Authorized Distributor</div>
            </td>
            <td width="50%" align="right" style="padding:22px 36px 16px 20px; vertical-align:middle; color:#0c3a45; font-size:12px; line-height:18px; letter-spacing:0; text-transform:uppercase;">MEAN WELL POWER SUPPLY SOLUTIONS</td>
          </tr>
        </table>
      </td>
    </tr>
    <tr>
      <td style="padding:0; background-color:#07344b;">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="width:100%; border-collapse:collapse;">
          <tr>
            <td style="padding:42px 38px; background:#05273a;">
              <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="width:100%; border-collapse:collapse;">
                <tr>
                  <td width="68%" style="vertical-align:top; padding-right:28px;">
                    <div style="font-size:12px; line-height:16px; color:#8af5a7; font-weight:800; text-transform:uppercase;">${escapeHtml(followUpLabel)}</div>
                    ${heroHeadingHtml}
                    <p style="margin:0; color:#dce9ed; font-size:15px; line-height:24px;">${marketSubtitle}</p>
                  </td>
                  <td width="32%" style="vertical-align:top; border-left:1px solid rgba(255,255,255,0.18); padding-left:26px;">
                    <div style="font-size:11px; line-height:15px; color:#9fc2cb; text-transform:uppercase;">Previous contact</div>
                    <div style="padding:7px 0 0 0; font-size:18px; line-height:22px; color:#ffffff; font-weight:800;">${escapeHtml(previousContactText(data.client.previousContactCount))}</div>
                    ${nextStepHtml}
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr><td style="height:5px; background:#43b96d; font-size:0; line-height:0;">&nbsp;</td></tr>
        </table>
      </td>
    </tr>
    <tr>
      <td style="padding:34px 38px 10px 38px; background:#ffffff;">
        <p style="margin:0 0 22px 0; color:#053b39; font-size:20px; line-height:26px; font-weight:800;">${escapeHtml(greeting(data.client.contact, data.client.company))}</p>
        ${introParagraphs}
        ${scenariosHtml}
      </td>
    </tr>
    <tr>
      <td style="padding:0 38px 8px 38px; background:#ffffff;">
        <div style="font-size:12px; line-height:16px; color:#2ea85e; font-weight:800; text-transform:uppercase;">Suggested starting models</div>
        <h2 style="margin:8px 0 14px 0; color:#07344b; font-size:24px; line-height:30px; font-weight:800; letter-spacing:0;">${escapeHtml(shortlistHeading)}</h2>
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="width:100%; border-collapse:collapse;">${renderProductCards(data.products)}</table>
      </td>
    </tr>
    ${bottomSectionRow}
    <tr>
      <td style="padding:0 38px 36px 38px; background:#ffffff;">
        <p style="margin:22px 0 0 0; color:#263940; font-size:15px; line-height:22px;">Best regards,</p>
        ${salespersonSignatureHtml(person)}
      </td>
    </tr>
  </table>`.trim();

  // Clean plain-text generation for text email clients or clipboard
  const plainTextLines = [
    `Subject: ${finalSubject}`,
    '',
    greeting(data.client.contact, data.client.company),
    '',
    data.intro,
    campaignRenderer ? [data.hero.title, data.hero.highlight, data.hero.description].filter(Boolean).join('\n') : '',
    '',
    data.scenarios.map((s) => `• ${s.tag}: ${s.headline}${s.detail ? ` (${s.detail})` : ''}`).join('\n'),
    '',
    `RECOMMENDED MODELS:`,
    data.products.map((p) => `- ${p.model} (${p.descriptionOverride !== undefined ? p.descriptionOverride : p.category}): ${formatPrice(p)}${priceNote(p) ? ` (${priceNote(p)})` : ''}${['outdoor-led-power', 'indoor-led-power', 'pcb-power', 'display-power', 'grow-light-power', 'led-signage-power', 'security-power', 'inverter-power'].includes(data.templateId) && p.highlights.length ? '\n' + p.highlights.map((text) => `  • ${text}`).join('\n') : ''}`).join('\n'),
    '',
    data.fitReason ? `WHY THIS FITS:\n${data.fitReason}\n` : '',
    data.closing,
    campaignRenderer && data.cta.label ? `${data.cta.label}: ${/^(https?:\/\/|mailto:)/i.test(data.cta.url) ? data.cta.url : `mailto:${person.email}?subject=${mailtoSubject}`}` : '',
    '',
    `Best regards,`,
    `${person.name} | ${person.title}`,
    `E-mail: ${person.email}`,
  ].filter((line) => line !== undefined && line !== null);

  const plainText = plainTextLines.join('\n').replace(/\n{3,}/g, '\n\n').trim();

  return {
    html: applyEmailTableDefaults(campaignRenderer ? campaignRenderer(data, person, finalSubject, { escapeHtml, escapeAttribute, paragraphs, greeting, formatPrice, priceNote, salespersonSignatureHtml: data.compatibilityMode ? (p) => compatibleSignature(p, { escapeHtml, escapeAttribute }) : salespersonSignatureHtml, signatureAssets }) : (data.compatibilityMode ? html.replace(salespersonSignatureHtml(person), compatibleSignature(person, { escapeHtml, escapeAttribute })) : html)),
    plainText,
    subject: finalSubject,
    data,
  };
}
