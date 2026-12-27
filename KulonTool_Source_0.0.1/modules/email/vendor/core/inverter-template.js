import { renderMedicalEmail } from './medical-template.js';

export function renderInverterEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'nibianbg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 330,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 350, badgeRowWidth: 316,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 12,
    heading: 'Recommended Inverter Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['nibianicon_1', 'Pure Sine Wave<br>Output', 36, 28],
      ['nibianicon_2', 'Reliable<br>Performance', 30, 36],
      ['nibianicon_3', 'Wide Application<br>Range', 34, 34],
    ],
    series: {
      NTS: 'Industrial Pure Sine Wave Inverters',
      NTU: 'Inverters with AC Bypass',
      NTN: 'Integrated Inverter & Charger Solutions',
    },
  });
}
