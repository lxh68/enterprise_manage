import { findTemplate } from './templates.js';
import { groupProductRows } from './schema.js';

/** Shared campaign layout; artwork and series copy are configured per template. */
export function renderMedicalEmail(data, person, subject, helpers, campaign = {}) {
  const { escapeHtml: e, escapeAttribute: a, paragraphs, greeting, formatPrice, priceNote, salespersonSignatureHtml } = helpers;
  const table = (content, style = '') => `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:collapse;${style}">${content}</table>`;
  const row = (content, padding = '20px 36px') => `<tr><td style="padding:${padding};">${content}</td></tr>`;
  const base = /^https?:\/\/[^\s<>"'`\\]+$/i.test(data.hero.assetBaseUrl) ? data.hero.assetBaseUrl.replace(/\/+$/, '') : '';
  // Accept the uploaded image folder itself as well as the legacy parent URL.
  const assetDirectory = /\/(?:email-)?icon$/i.test(base) ? base : `${base}/icon`;
  const asset = (name) => `${assetDirectory}/${name}.png`;
  const icon = (name, width, alt = '', height = width) => `<img src="${a(asset(name))}" width="${width}" height="${height}" alt="${a(alt)}" style="display:block;width:${width}px;height:${height}px;object-fit:contain;border:0;">`;
  const background = asset(campaign.background || 'yiliaobg') + (campaign.backgroundVersion ? `?v=${encodeURIComponent(campaign.backgroundVersion)}` : '');
  const heroHeight = campaign.heroHeight || 316;
  const backgroundHeight = campaign.backgroundHeight || 1260;

  const heroBadges = table(`<tr>${(campaign.badges || [
    ['Medical_Signage', '2×MOPP', 26, 30],
    ['ECG', 'BF Rated', 34, 30],
    ['Customer_Service', 'Fast Technical<br>Support', 30, 30],
  ]).map(([name, label, width, height]) => `<td width="33.33%" valign="top" align="center" style="padding:0 8px 0 0;">${table(`<tr><td align="center"><table role="presentation" width="52" height="52" cellpadding="0" cellspacing="0" border="0" style="width:52px;height:52px;background:${a(campaign.badgeBackground || '#e5f6ee')};${campaign.badgeBorder ? `border:${a(campaign.badgeBorder)};` : ''}border-radius:50%;"><tr><td align="center" valign="middle">${icon(name, width, '', height)}</td></tr></table></td></tr><tr><td align="center" style="padding-top:7px;color:#344253;font-size:${campaign.badgeFontSize || 14}px;line-height:18px;font-weight:bold;">${label}</td></tr>`)}</td>`).join('')}</tr>`);

  const serviceIcons = ['Module', 'Completed', 'Message'];
  const benefits = data.scenarios.length ? row(table(`<tr>${data.scenarios.map((s, i) => `<td width="${100 / data.scenarios.length}%" valign="middle" style="padding:18px 10px;">${table(`<tr><td width="54" valign="middle" style="width:54px;">${icon(serviceIcons[i % serviceIcons.length], 44)}</td><td valign="middle" style="${i < data.scenarios.length - 1 ? 'border-right:1px solid #ccd9df;' : ''}padding:0 8px;color:#3d4a5a;font-size:${campaign.benefitFontSize || 14}px;line-height:19px;font-weight:bold;">${e(s.tag)}${s.headline && s.headline !== s.tag ? `<br>${e(s.headline)}` : ''}${s.detail ? `<div style="margin-top:5px;font-size:11px;line-height:16px;font-weight:normal;">${e(s.detail)}</div>` : ''}</td></tr>`)}</td>`).join('')}</tr>`, 'background:#f2f6f5;border-radius:5px;'), '0 24px 22px') : '';

  const template = findTemplate(data.templateId);
  const productSlots = [...(template.emptyShowcaseSeries || []).map(() => null), ...data.products];
  const productRows = [];
  for (const products of groupProductRows(productSlots)) {
    const width = (100 / products.length).toFixed(2);
    const compact = products.length === 4;
    const imageWidth = Math.min(180, Math.floor(672 / products.length) - 24);
    const imageHeight = compact ? 104 : 128;
    const cells = products.map((p) => {
      if (!p) return `<td width="${width}%"></td>`;
      const presentation = template.productPresentation?.[p.model];
      if (!p.imageUrl && template.defaultProductImages?.[p.model]) {
        p = { ...p, imageUrl: template.defaultProductImages[p.model], imageSource: 'template_series_asset' };
      }
      const isGsm = /^GSM/i.test(p.family || p.model);
      const medicalSeries = /^(MSP|RPS|GSM)/i.exec(p.family || p.model)?.[1]?.toUpperCase();
      const configuredSeries = Object.keys(campaign.series || {}).find((key) => (p.family || p.model).toUpperCase().startsWith(key));
      const productTitle = presentation?.title || campaign.seriesTitles?.[configuredSeries] || (configuredSeries ? `${configuredSeries} Series` : medicalSeries ? `${medicalSeries} Series` : p.model);
      const category = p.descriptionOverride !== undefined ? p.descriptionOverride : presentation?.description || (configuredSeries ? campaign.series[configuredSeries] : /^MSP/i.test(p.family || p.model) ? 'Enclosed medical power supply' : /^RPS/i.test(p.family || p.model) ? 'Open frame medical power supply' : isGsm ? 'Medical power adapter' : p.category);
      const image = p.imageUrl
        ? `<img src="${a(p.imageUrl)}" width="${imageWidth}" alt="MEAN WELL ${a(p.imageSource === 'template_series_asset' && configuredSeries ? `${configuredSeries} Series` : p.model)}" style="display:block;width:auto;height:auto;max-width:${imageWidth}px;max-height:${imageHeight}px;border:0;">`
        : `<div style="color:#078b45;font-size:25px;line-height:34px;font-weight:bold;">${e(isGsm ? 'GSM Series' : p.family || p.model)}<br><span style="color:#6c7a83;font-size:12px;font-weight:normal;">${e(category)}</span></div>`;
      const highlights = campaign.showProductHighlights && p.highlights.length ? table(p.highlights.map((text) => `<tr><td width="12" valign="top" style="width:12px;color:#009b69;font-size:16px;line-height:18px;">&#8226;</td><td valign="top" style="padding-bottom:3px;font-size:12px;line-height:18px;color:#3d4a5a;">${e(text)}</td></tr>`).join(''), 'margin-top:8px;') : '';
      return `<td width="${width}%" valign="top" style="padding:0 4px 10px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" data-product-card="true" style="width:100%;table-layout:fixed;border-collapse:collapse;border:1px solid #dce5e9;border-radius:3px;background:#ffffff;"><tr><td align="center" height="${imageHeight}" style="height:${imageHeight}px;padding:8px 6px;">${image}</td></tr><tr><td valign="top" data-product-copy="true" style="padding:4px 10px 12px;vertical-align:top;overflow-wrap:anywhere;word-break:break-word;"><div style="font-size:${compact ? 14 : campaign.productTitleFontSize || 18}px;line-height:21px;font-weight:bold;color:#101c2e;">${e(productTitle)}</div><div style="font-size:12px;line-height:18px;color:#5b6875;margin-top:3px;">${e(category)}</div>${highlights}<div style="font-size:11px;line-height:16px;color:#536170;margin-top:5px;">${e(p.model)}</div><div style="font-size:${compact ? 11 : 12}px;line-height:${compact ? 16 : 18}px;color:#078b45;margin-top:3px;">${formatPrice(p)}</div>${priceNote && priceNote(p) ? `<div style="font-size:11px;line-height:16px;color:#6c7c82;margin-top:2px;">${e(priceNote(p))}</div>` : ''}</td></tr></table></td>`;
    });
    productRows.push(`<tr><td style="padding:0;">${table(`<tr data-product-row="${products.length}">${cells.join('')}</tr>`, 'table-layout:fixed;')}</td></tr>`);
  }

  const href = /^(https?:\/\/|mailto:)/i.test(data.cta.url) ? data.cta.url : `mailto:${(person && person.email) || 'sales@kulon.com'}?subject=${encodeURIComponent(subject)}`;
  // A fixed table cell supplies the button box even if a mail editor strips
  // anchor padding/display. Non-breaking spaces keep the arrow with the label.
  const ctaLabel = e(data.cta.label.replace(/\s+/g, ' ').trim()).replace(/ /g, '&#160;');
  const cta = data.cta.label ? `<table role="presentation" width="180" cellpadding="0" cellspacing="0" border="0" bgcolor="#008e43" style="width:180px;min-width:180px;border-collapse:separate;border-spacing:0;table-layout:fixed;background-color:#008e43;border-radius:7px;"><tr><td width="180" height="48" align="center" valign="middle" nowrap="nowrap" bgcolor="#008e43" style="width:180px;height:48px;padding:0;text-align:center;vertical-align:middle;background-color:#008e43;border-radius:7px;white-space:nowrap;font-family:Arial,Helvetica,sans-serif;font-size:13px;line-height:48px;mso-line-height-rule:exactly;"><a href="${a(href)}" aria-label="${a(data.cta.label)}" style="display:block;width:180px;padding:0;color:#ffffff !important;font-family:Arial,Helvetica,sans-serif !important;font-size:13px !important;line-height:48px;mso-line-height-rule:exactly;font-weight:bold;text-align:center;text-decoration:none !important;white-space:nowrap;">${ctaLabel}&#160;&#160;&#8250;</a></td></tr></table>` : '';
  const contact = data.client.contact || (data.client.company ? '' : 'Valued Customer');
  const introRow = row(`<h2 style="font-size:20px;line-height:26px;margin:0 0 8px;font-weight:bold;color:#101c2e;">${e(greeting(contact, data.client.company))}</h2>${paragraphs(data.intro).replaceAll('font-size:16px; line-height:26px;', 'font-size:14px; line-height:21px;')}`, '16px 36px 4px');
  const heroProduct = data.products.find((p) => /^MSP|^RPS|^GSM/i.test(p.model) && p.imageUrl) || data.products.find((p) => p.imageUrl);
  const compatibleHero = `
    ${row(`<img src="${a(helpers.signatureAssets.brandLogo)}" width="300" alt="MEAN WELL / KULON — Global Authorized Distributor" style="display:block;width:300px;height:auto;border:0;"><p style="margin:8px 0 0;font-size:12px;line-height:18px;color:#536170;">Your Reliable Power Supply Partner for a Healthier World</p>`, '20px 36px')}
    <tr><td bgcolor="#008943" height="3" style="height:3px;font-size:0;line-height:0;background-color:#008943;">&nbsp;</td></tr>
    ${row(table(`<tr><td valign="top" style="padding:4px 16px 0 0;">${data.hero.title ? `<h1 style="margin:0;font-size:28px;line-height:34px;color:#080f19;">${e(data.hero.title)}</h1>` : ''}${data.hero.highlight ? `<div style="font-size:28px;line-height:34px;font-weight:bold;color:#00893e;">${e(data.hero.highlight)}</div>` : ''}${data.hero.description ? `<p style="margin:12px 0 20px;font-size:14px;line-height:21px;color:#4b596b;">${e(data.hero.description)}</p>` : ''}${heroBadges}</td>${heroProduct ? `<td width="210" valign="middle" align="center" style="width:210px;padding:12px 0;"><img src="${a(heroProduct.imageUrl)}" width="200" alt="MEAN WELL ${a(heroProduct.model)}" style="display:block;width:200px;height:auto;border:0;"></td>` : ''}</tr>`), '24px 36px')}`;

  // yiliaobg.png is the FULL 948×1659 canvas, including its header. Preserve
  // its aspect ratio at 720×1260 rather than stretching it to content height.
  const content = `
    <tr><td height="90" aria-label="MEAN WELL / KULON — Global Authorized Distributor" style="height:90px;padding:0;font-size:0;line-height:0;">&nbsp;</td></tr>
    <tr><td height="${heroHeight}" valign="top" style="height:${heroHeight}px;padding:0;vertical-align:top;">${table(`<tr><td width="${campaign.heroTextWidth || 430}" valign="top" style="width:${campaign.heroTextWidth || 430}px;padding:${campaign.heroTopPadding ?? 39}px 0 20px 36px;">${data.hero.title ? `<h1 style="margin:0;color:#080f19;font-size:34px;line-height:39px;font-weight:bold;letter-spacing:-0.8px;">${e(data.hero.title)}</h1>` : ''}${data.hero.highlight ? `<div style="${campaign.heroHighlightWidth ? `width:${campaign.heroHighlightWidth}px;` : ''}color:#00893e;font-size:${campaign.heroHighlightFontSize || 34}px;line-height:39px;font-weight:bold;letter-spacing:-0.8px;">${e(data.hero.highlight)}</div>` : ''}${data.hero.description ? `<p style="margin:12px 0 ${campaign.descriptionBottomMargin ?? 20}px;width:${campaign.descriptionWidth || 390}px;color:#4b596b;font-size:15px;line-height:21px;">${e(data.hero.description)}</p>` : ''}<table role="presentation" width="${campaign.badgeRowWidth || 316}" cellpadding="0" cellspacing="0" border="0" style="width:${campaign.badgeRowWidth || 316}px;border-collapse:collapse;"><tr><td>${heroBadges}</td></tr></table></td><td width="${720 - (campaign.heroTextWidth || 430)}" style="width:${720 - (campaign.heroTextWidth || 430)}px;padding:0;">&nbsp;</td></tr>`)}</td></tr>
    ${introRow}
    ${benefits}
    ${data.products.length ? row(`<h2 style="margin:0 0 12px 0;padding:0;font-size:22px;line-height:28px;font-weight:bold;color:#101c2e;white-space:normal;word-break:normal;overflow-wrap:normal;">${e(template.campaignHeading || campaign.heading || 'Recommended Medical Power Solutions')}</h2>${table(productRows.join(''), 'table-layout:fixed;')}`, '0 24px 8px') : ''}
    ${data.nextStep || data.fitReason || cta ? row(table(`<tr><td width="64" valign="middle" align="center" style="width:64px;padding:16px 12px;">${icon('Checklist', 32, '', 38)}</td><td valign="middle" style="padding:16px 16px 16px 0;">${table(`<tr><td style="border-left:1px solid #b9cfd0;padding-left:20px;"><div style="color:#008943;font-size:14px;line-height:20px;font-weight:bold;">${e(data.nextStep)}</div>${data.fitReason ? `<div style="color:#536170;font-size:12px;line-height:18px;margin-top:5px;">${e(data.fitReason)}</div>` : ''}</td></tr>`)}</td>${cta ? `<td width="194" valign="middle" align="right" style="width:194px;min-width:194px;padding:16px 14px 16px 0;">${cta}</td>` : ''}</tr>`, 'background:#f0f8f3;border-radius:8px;'), '0 12px 6px') : ''}
    ${data.closing ? row(paragraphs(data.closing), '12px 32px 0') : ''}
    ${row(`<p style="margin:10px 0 16px;font-size:13px;color:#536170;">Best regards,</p>${salespersonSignatureHtml(person, { contentWidth: 672, padding: 0 })}`, '0 24px 10px')}
  `;

  if (data.compatibilityMode) {
    // Real img elements survive editors that remove every background attribute.
    // Omit the artwork's fixed spacer rows as well as its decorative background.
    const body = content.slice(content.indexOf(introRow));
    return `<table id="email-content" role="presentation" width="720" cellpadding="0" cellspacing="0" border="0" style="width:720px;max-width:720px;border-collapse:collapse;background-color:#ffffff;color:#101c2e;font-family:Arial,Helvetica,sans-serif;">${compatibleHero}${body}</table>`;
  }

  // VML counterpart for desktop Outlook. White fallback keeps copy legible
  // when remote images are blocked; actual email-client rendering varies.
  return `<table id="email-content" role="presentation" width="720" cellpadding="0" cellspacing="0" border="0" style="width:720px;max-width:720px;border-collapse:collapse;background:#ffffff;color:#101c2e;font-family:Arial,Helvetica,sans-serif;"><tr><td background="${a(background)}" valign="top" style="padding:0;background-color:#ffffff;background-image:url('${a(background)}');background-repeat:no-repeat;background-position:center top;background-size:720px ${backgroundHeight}px;">
    <!--[if gte mso 9]><v:rect xmlns:v="urn:schemas-microsoft-com:vml" fill="true" stroke="false" style="width:540pt;"><v:fill type="frame" src="${a(background)}" color="#ffffff" aspect="atleast" origin="0,0" position="0,0" size="540pt,${backgroundHeight * 0.75}pt"/><v:textbox inset="0,0,0,0" style="mso-fit-shape-to-text:true;"><![endif]-->
    ${table(content)}
    <!--[if gte mso 9]></v:textbox></v:rect><![endif]-->
  </td></tr></table>`;
}
