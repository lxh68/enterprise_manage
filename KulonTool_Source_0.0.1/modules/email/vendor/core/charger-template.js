import { renderMedicalEmail } from './medical-template.js';

export function renderChargerEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'chongdianqibg', backgroundVersion: '20261016-1',
    backgroundHeight: 1271, heroHeight: 344,
    descriptionWidth: 350, badgeRowWidth: 316,
    heading: 'Recommended Charger Solutions',
    badges: [
      ['chongdianicon_1', 'Smart<br>Charging', 26, 36],
      ['chongdianicon_2', 'High<br>Efficiency', 32, 36],
      ['chongdianicon_3', 'Safety<br>Protection', 32, 36],
    ],
    series: {
      NPB: 'Smart Battery Chargers',
      ENC: 'Compact Enclosed Chargers',
      GC: 'External Charging Solutions',
    },
    seriesTitles: { GC: 'Desktop Chargers' },
  });
}
