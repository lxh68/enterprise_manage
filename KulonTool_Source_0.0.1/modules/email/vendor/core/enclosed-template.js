import { renderMedicalEmail } from './medical-template.js';

export function renderEnclosedEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'jikebg', backgroundVersion: '20261019-1',
    backgroundHeight: 1258, heroHeight: 328,
    descriptionWidth: 350, badgeRowWidth: 316,
    badgeBackground: '#e7f3ff',
    badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended Enclosed Type Solutions',
    badges: [
      ['jikeicon_1', 'High Reliability', 30, 36],
      ['jikeicon_2', 'Stable<br>Performance', 34, 34],
      ['jikeicon_3', 'Wide<br><span style="white-space:nowrap;">Product Range</span>', 34, 34],
    ],
    series: {
      LRS: 'Enclosed Switching Power Supplies',
      RSP: 'High Power Enclosed Power Supplies',
      UHP: 'Ultra Slim Enclosed Power Supplies',
    },
  });
}
