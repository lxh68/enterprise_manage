import { renderMedicalEmail } from './medical-template.js';

export function renderRainproofEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'fangyubg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 414,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 330, badgeRowWidth: 300,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended Rainproof Power Solutions',
    productTitleFontSize: 16,
    badges: [
      ['fangyuicon_1', 'Weather<br>Resistance', 34, 34],
      ['fangyuicon_2', 'Stable<br>Output', 34, 34],
      ['fangyuicon_3', 'Circuit<br>Protection', 30, 36],
    ],
    // ERPF must precede ERP because the shared matcher uses prefix matching.
    series: {
      ERPF: 'Reliable Rainproof Switching Solutions',
      ERP: 'Rainproof Metal Case Power Supplies',
      LPV: 'Compact Outdoor Power Supplies',
    },
    seriesTitles: { ERPF: 'Outdoor Enclosed Series' },
  });
}
