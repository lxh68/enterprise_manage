// Synthetic export worker; no HTTP listener or external requests. Never use for customer exports.
import { exportPreparedEmail } from './export-adapter.mjs';
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { data, format } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==', 'base64');
globalThis.fetch = async () => { throw new Error('Demo network disabled'); };
const result = await exportPreparedEmail(data, format, {
  fetcher: async () => new Response(image, { headers: { 'content-type': 'image/png' } })
});
process.stdout.write(JSON.stringify(result));
