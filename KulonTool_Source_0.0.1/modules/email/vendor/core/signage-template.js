import { renderMedicalEmail } from './medical-template.js';

export function renderSignageEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'ledsignagebg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 348,
    heroTextWidth: 430, heroHighlightFontSize: 30, heroHighlightWidth: 280,
    heroTopPadding: 26, descriptionBottomMargin: 12,
    descriptionWidth: 330, badgeRowWidth: 300,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended LED Signage Power Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['ledsignageicon_1', 'IP65/IP67<br>Protection', 28, 36],
      ['ledsignageicon_2', 'Stable<br>Performance', 30, 36],
      ['ledsignageicon_3', 'Flexible<br>Installation', 34, 34],
    ],
    series: {
      XLG: 'High Performance LED Drivers',
      HLG: 'Reliable LED Drivers for Signage',
      LPV: 'Cost-effective LED Power Supplies',
    },
  });
}
