import { renderMedicalEmail } from './medical-template.js';

export function renderIndoorLedEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'shineibg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 338,
    heroTextWidth: 510, heroHighlightFontSize: 30,
    descriptionWidth: 350, badgeRowWidth: 316,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended Indoor LED Driver Solutions',
    showProductHighlights: true, productTitleFontSize: 16,
    badges: [
      ['shineiicon_1', 'Stable<br>Dimming', 28, 36],
      ['shineiicon_2', 'High<br>Reliability', 30, 36],
      ['shineiicon_3', 'Flexible<br>Installation', 34, 34],
    ],
    series: {
      LCM: 'Constant Current LED Drivers',
      LPF: 'AC/DC LED Drivers',
      PWM: 'Constant Voltage PWM LED Drivers',
    },
  });
}
