import { renderMedicalEmail } from './medical-template.js';

export function renderDinRailEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'daoguibg', backgroundHeight: 1281, heroHeight: 332,
    backgroundVersion: '20261016-2',
    descriptionWidth: 370, badgeRowWidth: 300,
    heading: 'Recommended DIN Rail Power Solutions',
    badges: [
      ['daoguiicon_1', 'DIN Rail<br>Mounting', 30, 38],
      ['daoguiicon_3', 'High Conversion<br>Efficiency', 38, 30],
      ['daoguiicon_2', 'Multiple<br>Protection', 30, 38],
    ],
    series: {
      HDR: 'Ultra-slim DIN Rail Power Supplies',
      NDR: 'Industrial DIN Rail Power Supplies',
      XDR: 'Advanced DIN Rail Power Solutions',
    },
  });
}
