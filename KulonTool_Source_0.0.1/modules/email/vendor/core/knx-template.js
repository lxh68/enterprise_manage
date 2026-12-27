import { renderMedicalEmail } from './medical-template.js';

export function renderKnxEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'KNXbg', backgroundVersion: '20261019-1',
    backgroundHeight: 1260, heroHeight: 326,
    heroTextWidth: 430, heroHighlightFontSize: 30,
    descriptionWidth: 330, badgeRowWidth: 300,
    badgeBackground: '#e7f3ff', badgeBorder: '2px solid #ffffff', badgeFontSize: 13,
    heading: 'Recommended KNX Power & Control Solutions',
    productTitleFontSize: 16, benefitFontSize: 12,
    badges: [
      ['KNXicon_1', 'KNX System<br>Connectivity', 34, 34],
      ['KNXicon_2', 'DIN Rail<br>Design', 34, 34],
      ['KNXicon_3', 'Smart Lighting<br>Control', 34, 34],
    ],
    series: {
      KNX: 'Supplies for building automation',
      KSI: 'Communication & system integration',
      KSC: 'Communication & system integration',
      KAA: 'Controllers and dimming solutions',
      DLC: 'Controllers and dimming solutions',
    },
    seriesTitles: {
      KNX: 'KNX Bus Power',
      KSI: 'KNX Interfaces',
      KSC: 'KNX Interfaces',
      KAA: 'KNX Lighting Control',
      DLC: 'KNX Lighting Control',
    },
  });
}
