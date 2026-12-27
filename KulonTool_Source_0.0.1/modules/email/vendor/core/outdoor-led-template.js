import { renderMedicalEmail } from './medical-template.js';

export function renderOutdoorLedEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'shiwaibg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 328,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 350, badgeRowWidth: 316,
    badgeBackground: '#edf7ff', badgeBorder: '2px solid #d4e2e8', badgeFontSize: 13,
    heading: 'Recommended Outdoor LED Driver Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['shiwaiicon_1', 'IP67/IP65<br>Protection', 30, 36],
      ['shiwaiicon_2', 'High<br>Reliability', 36, 36],
      ['shiwaiicon_3', 'Wide Input<br>Voltage', 34, 36],
    ],
    series: {
      HLG: 'High Power Outdoor LED Drivers',
      ELG: 'Constant Current LED Drivers',
      XLG: 'Versatile Outdoor LED Drivers',
      LPV: 'Versatile Outdoor LED Drivers',
      HVG: 'Versatile Outdoor LED Drivers',
    },
    seriesTitles: { XLG: 'XLG / LPV / HVG Series', LPV: 'XLG / LPV / HVG Series', HVG: 'XLG / LPV / HVG Series' },
  });
}
