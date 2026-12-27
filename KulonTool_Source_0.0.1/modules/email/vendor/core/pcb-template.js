import { renderMedicalEmail } from './medical-template.js';

export function renderPcbEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'pcbbg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 326,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 350, badgeRowWidth: 316,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended PCB Type Power Supply Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['pcbicon_1', 'High<br>Efficiency', 28, 36],
      ['pcbicon_2', 'Stable<br>Performance', 30, 36],
      ['pcbicon_3', 'Flexible<br>Integration', 34, 34],
    ],
    series: {
      EPS: 'Cost-effective PCB Power Supplies',
      IRM: 'Compact & Reliable PCB Modules',
      EPP: 'Flexible Integration for Your Projects',
    },
    seriesTitles: {
      EPS: 'Open Frame Series',
      IRM: 'Encapsulated Series',
      EPP: 'PCB Integration Solutions',
    },
  });
}
