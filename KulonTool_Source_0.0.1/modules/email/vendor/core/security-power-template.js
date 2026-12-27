import { renderMedicalEmail } from './medical-template.js';

export function renderSecurityPowerEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'anfangbg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 326,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 350, badgeRowWidth: 316,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended Security Power Supply Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['anfangicon_1', 'High<br>Reliability', 30, 36],
      ['anfangicon_2', 'Backup<br>Power Support', 44, 36],
      ['anfangicon_3', 'Flexible<br>Installation', 34, 34],
    ],
    series: {
      PSC: 'Open Frame AC/DC Power Supplies',
      DRC: 'DIN-Rail AC/DC Power Supplies',
      ADS: 'Enclosed AC/DC Power Supplies',
    },
  });
}
