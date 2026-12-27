import { renderMedicalEmail } from './medical-template.js';

export function renderDisplayEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'ledbg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 350,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 340, badgeRowWidth: 300,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended LED Display Power Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['pcbicon_1', 'High<br>Efficiency', 28, 36],
      ['pcbicon_2', 'Stable<br>Performance', 30, 36],
      ['pcbicon_3', 'Flexible<br>Integration', 34, 34],
    ],
    series: {
      LRS: 'Enclosed Switching Power Supplies',
      RSP: 'Compact Enclosed Power Supplies',
      UHP: 'Ultra Slim Power Supplies',
    },
  });
}
