import { renderMedicalEmail } from './medical-template.js';

export function renderGrowLightEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'zhiwubg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 338,
    heroTextWidth: 430, heroHighlightFontSize: 30,
    heroTopPadding: 26, descriptionBottomMargin: 12,
    descriptionWidth: 330, badgeRowWidth: 300,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended LED Grow Light Driver Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['zhiwuicon_1', 'Stable<br>Output', 34, 34],
      ['zhiwuicon_2', 'High<br>Efficiency', 30, 36],
      ['zhiwuicon_3', 'IP67<br>Protection', 28, 36],
    ],
    series: {
      HBG: 'Round LED Drivers for High Bay',
      XLG: 'High Performance LED Drivers',
      HLG: 'Reliable LED Driver Solutions',
    },
  });
}
