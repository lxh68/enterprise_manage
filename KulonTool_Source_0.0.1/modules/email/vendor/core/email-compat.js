/** Keep layout tables from inheriting the mail editor's visible cell borders. */
export function applyEmailTableDefaults(html) {
  return html.replace(/<(table|td|th)\b([^>]*)>/gi, (tag, name, attributes) => {
    const styleMatch = /\bstyle="([^"]*)"/i.exec(attributes);
    const existing = (styleMatch?.[1] || '').replace(
      /(^|;)\s*(border(?:-(?:top|right|bottom|left))?)\s*:\s*([^;]+)/gi,
      (_, separator, property, value) => `${separator}${property}:${value.replace(/\s*!important\s*/gi, '').trim()} !important`,
    );
    const defaults = `border:0 !important;outline:none;${name.toLowerCase() === 'table' ? 'mso-table-lspace:0pt;mso-table-rspace:0pt;' : ''}`;
    const style = `style="${defaults}${existing}"`;
    const updated = styleMatch ? attributes.replace(styleMatch[0], style) : `${attributes} ${style}`;
    return `<${name}${updated}>`;
  });
}
