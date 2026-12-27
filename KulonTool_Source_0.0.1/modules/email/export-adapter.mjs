// Internal adapter only. No HTTP listener, credentials, Python bridge or automatic sending.
import { compilePreparedEmail } from './compiler-adapter.js';
import { prepareEmailExport, replaceImageReferences, buildEml } from './vendor/core/email-export.js';

export async function exportPreparedEmail(data, format, options) {
  if (!['png', 'eml'].includes(format)) throw new Error('Unsupported export format');
  const snapshot = compilePreparedEmail(data).data;
  const prepared = await prepareEmailExport(snapshot, options);
  return format === 'eml'
    ? { kind: 'eml', contentType: 'message/rfc822', body: buildEml(prepared), subject: prepared.subject }
    : { kind: 'png-render-input', contentType: 'text/html',
        body: replaceImageReferences(prepared.html, prepared.assets, true), subject: prepared.subject };
}
