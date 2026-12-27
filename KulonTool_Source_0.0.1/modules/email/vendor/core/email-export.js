import { randomUUID } from 'node:crypto';
import { compileEmail } from './compiler.js';

const hosts = new Set(['meanwell.business', 'www.meanwell.com.cn', 'meanwell.com.cn', 'www.meanwell.com', 'pub-161d31c7e4b54d4883f5edb4302ecaf3.r2.dev']);
const MAX_IMAGE = 5 * 1024 * 1024;
const decode = (s) => s.replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"');

export function validateImageUrl(value) {
  const url = new URL(value);
  if (url.protocol !== 'https:' || !hosts.has(url.hostname) || url.username || url.password || (url.port && url.port !== '443')) {
    throw new Error('导出图片地址不受支持，请使用已配置的 R2 或明纬公网图片地址');
  }
  return url;
}

export function imageReferences(html) {
  const refs = new Set();
  for (const match of html.matchAll(/\b(?:src|background)="([^"]+)"|url\(\s*['"]?([^)'"\s]+)['"]?\s*\)/gi)) {
    refs.add(decode(match[1] || match[2]));
  }
  return [...refs];
}

function imageType(bytes) {
  if (bytes.subarray(0, 8).equals(Buffer.from([137,80,78,71,13,10,26,10]))) return 'image/png';
  if (bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) return 'image/jpeg';
  if (/^GIF8[79]a/.test(bytes.subarray(0, 6).toString())) return 'image/gif';
  if (bytes.toString('ascii', 0, 4) === 'RIFF' && bytes.toString('ascii', 8, 12) === 'WEBP') return 'image/webp';
  throw new Error('图片返回的内容不是支持的 PNG/JPEG/GIF/WebP 文件');
}

async function loadImage(source, fetcher) {
  let bytes;
  if (source.startsWith('data:')) {
    const match = /^data:image\/(?:png|jpeg|gif|webp);base64,([\da-z+/=\s]+)$/i.exec(source);
    if (!match || match[1].length > MAX_IMAGE * 1.4) throw new Error('内嵌图片格式或大小不受支持');
    bytes = Buffer.from(match[1], 'base64');
  } else {
    let url = validateImageUrl(source);
    for (let redirects = 0; redirects <= 3; redirects++) {
      const response = await fetcher(url, { redirect: 'manual', signal: AbortSignal.timeout(20000) });
      if ([301,302,303,307,308].includes(response.status)) {
        url = validateImageUrl(new URL(response.headers.get('location'), url).href);
        await response.body?.cancel();
        continue;
      }
      if (!response.ok) throw new Error(`图片下载失败（${response.status}）：${url.pathname}`);
      const chunks = []; let size = 0;
      for await (const chunk of response.body) {
        size += chunk.length;
        if (size > MAX_IMAGE) throw new Error('单张图片超过 5 MB');
        chunks.push(chunk);
      }
      bytes = Buffer.concat(chunks);
      break;
    }
    if (!bytes) throw new Error('图片重定向次数过多');
  }
  if (bytes.length > MAX_IMAGE) throw new Error('单张图片超过 5 MB');
  return { contentType: imageType(bytes), base64: bytes.toString('base64'), size: bytes.length };
}

export async function prepareEmailExport(data, { fetcher = fetch } = {}) {
  const result = compileEmail(data);
  const refs = imageReferences(result.html);
  if (refs.length > 40) throw new Error('导出最多支持 40 张图片');
  const assets = []; let total = 0;
  // Limit simultaneous outbound requests while keeping the UI responsive.
  for (let start = 0; start < refs.length; start += 3) {
    const batch = await Promise.all(refs.slice(start, start + 3).map(async (url, offset) => ({
      url, cid: `image-${start + offset}@kulon.local`, ...await loadImage(url, fetcher),
    })));
    for (const asset of batch) {
      total += asset.size;
      if (total > 20 * 1024 * 1024) throw new Error('图片总量超过 20 MB');
      assets.push(asset);
    }
  }
  return { ...result, assets };
}

export function replaceImageReferences(html, assets, inline = false) {
  const replacements = new Map(assets.map((a) => [a.url, inline ? `data:${a.contentType};base64,${a.base64}` : `cid:${a.cid}`]));
  return html.replace(/(\b(?:src|background)=")([^"]+)(")|(url\(\s*['"]?)([^)'"\s]+)(['"]?\s*\))/gi,
    (whole, a, b, c, d, e, f) => {
      const replacement = replacements.get(decode(b || e));
      return replacement ? `${a || d}${replacement}${c || f}` : whole;
    });
}

const base64Lines = (value) => value.match(/.{1,76}/g)?.join('\r\n') || '';
function encodedSubject(subject) {
  // Each encoded word stays below RFC 2047's 75-character limit, without splitting Unicode.
  const chunks = []; let chunk = '';
  for (const char of String(subject).replace(/[\r\n]/g, ' ')) {
    if (Buffer.byteLength(chunk + char) > 42) { chunks.push(chunk); chunk = ''; }
    chunk += char;
  }
  if (chunk) chunks.push(chunk);
  return chunks.map((s) => `=?UTF-8?B?${Buffer.from(s).toString('base64')}?=`).join('\r\n ');
}

export function buildEml(prepared) {
  const related = `related_${randomUUID()}`, alternative = `alternative_${randomUUID()}`;
  const textPart = (type, text) => [`Content-Type: ${type}; charset=UTF-8`, 'Content-Transfer-Encoding: base64', '', base64Lines(Buffer.from(text).toString('base64'))].join('\r\n');
  const lines = [
    `Subject: ${encodedSubject(prepared.subject)}`, `Date: ${new Date().toUTCString()}`,
    `Message-ID: <${randomUUID()}@kulon.local>`, 'X-Unsent: 1', 'MIME-Version: 1.0',
    `Content-Type: multipart/related; boundary="${related}"`, '',
    `--${related}`, `Content-Type: multipart/alternative; boundary="${alternative}"`, '',
    `--${alternative}`, textPart('text/plain', prepared.plainText),
    `--${alternative}`, textPart('text/html', replaceImageReferences(prepared.html, prepared.assets)), `--${alternative}--`,
  ];
  for (const [i, asset] of prepared.assets.entries()) {
    const ext = asset.contentType.split('/')[1];
    lines.push(`--${related}`, `Content-Type: ${asset.contentType}; name="image-${i}.${ext}"`, 'Content-Transfer-Encoding: base64',
      `Content-ID: <${asset.cid}>`, `Content-Disposition: inline; filename="image-${i}.${ext}"`, '', base64Lines(asset.base64));
  }
  lines.push(`--${related}--`, '');
  return lines.join('\r\n');
}
