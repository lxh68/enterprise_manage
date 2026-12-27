import { renderMedicalEmail } from './medical-template.js';

export function renderAdaptorEmail(data, person, subject, helpers) {
  return renderMedicalEmail(data, person, subject, helpers, {
    background: 'shipeiqibg', backgroundVersion: '20261016-1',
    backgroundHeight: 1260, heroHeight: 316,
    descriptionWidth: 350, badgeRowWidth: 316,
    heading: 'Recommended Adaptor Solutions',
    badges: [
      ['shipeiicon_1', 'Wide AC<br>Input', 34, 34],
      ['shipeiicon_2', 'High<br>Efficiency', 34, 34],
      ['shipeiicon_3', 'Multiple<br>Protections', 30, 34],
    ],
    series: {
      GST18U: 'Compact External Power Solutions',
      GST18E: 'Compact External Power Solutions',
      SGA: 'Compact External Power Solutions',
      GST: 'Industrial AC/DC Power Adapters',
      GSM: 'Medical AC/DC Power Adapters',
    },
    seriesTitles: { GST18U: 'Plug-in Adapters', GST18E: 'Plug-in Adapters', SGA: 'Plug-in Adapters' },
  });
}
