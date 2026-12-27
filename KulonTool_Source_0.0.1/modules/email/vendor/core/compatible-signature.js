import { signatureAssets } from './salespeople.js';

/** Contact information stays readable even when a client hides external images. */
export function compatibleSignature(person, { escapeHtml: e, escapeAttribute: a }) {
  const image = (src, width, alt) => `<img src="${a(src)}" width="${width}" alt="${a(alt)}" style="display:block;width:${width}px;height:auto;border:0;">`;
  return `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:collapse;font-family:Arial,Helvetica,sans-serif;color:#344253;">
    <tr><td width="116" valign="top" style="width:116px;padding:12px 16px 12px 0;">${image(person.avatar, 100, person.name)}</td>
    <td valign="top" style="padding:12px 12px 12px 0;font-size:13px;line-height:21px;">
      <div style="font-size:21px;line-height:27px;font-weight:bold;">${e(person.name)}</div><div>${e(person.title)}</div>
      ${person.phone ? `<div>WhatsApp / WeChat: ${e(person.phone)}</div>` : ''}
      <div>E-mail: <a href="mailto:${a(person.email)}" style="color:#008943;">${e(person.email)}</a></div>
      <div><a href="https://www.meanwell-led.com/" style="color:#008943;">www.meanwell-led.com</a></div>
      <div><a href="https://www.meanwell-smps.com/" style="color:#008943;">www.meanwell-smps.com</a></div>
    </td><td width="100" valign="top" align="center" style="width:100px;padding:12px 0;">${person.qrUrl ? `${person.wecomUrl ? `<a href="${a(person.wecomUrl)}">` : ''}${image(person.qrUrl, 90, `Contact ${person.name}`)}${person.wecomUrl ? '</a>' : ''}<div style="font-size:11px;line-height:18px;">Scan to Contact</div>` : ''}</td></tr>
    <tr><td colspan="3" style="padding:16px 0 10px;border-top:2px solid #008943;">${image(signatureAssets.brandLogo, 280, 'MEAN WELL / KULON — Global Authorized Distributor')}</td></tr>
    <tr><td colspan="3" style="padding:0 0 16px;font-size:12px;line-height:21px;color:#536170;">Hangzhou Kulon Electronics Co., Ltd.<br><a href="https://www.facebook.com/KulonSMPS" style="color:#008943;">Facebook</a>&nbsp; | &nbsp;<a href="https://www.linkedin.com/company/kulon" style="color:#008943;">LinkedIn</a>&nbsp; | &nbsp;<a href="https://www.youtube.com/@MEANWELL-KULON" style="color:#008943;">YouTube</a>${person.wecomUrl ? `&nbsp; | &nbsp;<a href="${a(person.wecomUrl)}" style="color:#008943;">Contact on WeCom</a>` : ''}</td></tr>
  </table>`;
}

