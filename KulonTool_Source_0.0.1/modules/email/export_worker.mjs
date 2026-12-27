// Trusted Python composition invokes this worker; no HTTP endpoint or placeholder assets.
import { exportPreparedEmail } from './export-adapter.mjs';
const chunks = []; let size = 0;
for await (const chunk of process.stdin) {
  size += chunk.length;
  if (size > 2 * 1024 * 1024) throw new Error('Export input exceeds limit');
  chunks.push(chunk);
}
const { data, format } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const result = await exportPreparedEmail(data, format);
const raw = JSON.stringify(result);
if (Buffer.byteLength(raw) > 32 * 1024 * 1024) throw new Error('Export output exceeds limit');
process.stdout.write(raw);
