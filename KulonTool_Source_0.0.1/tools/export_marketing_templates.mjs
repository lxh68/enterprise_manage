// Generate a small identity-only reference from actual editor metadata.
// Never copy fixed promotional promises or technical highlights into trusted facts.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const source=path.join(root,'modules/email/vendor/core/templates.js');
const raw=fs.readFileSync(source);
const {builtinTemplates}=await import('data:text/javascript;base64,'+raw.toString('base64'));
const document={format:1,source_sha256:createHash('sha256').update(raw.toString('utf8').replaceAll('\r\n','\n')).digest('hex'),
  templates:builtinTemplates.map(t=>({id:t.id,name:t.name,showcase_models:t.defaultModels || []}))};
fs.writeFileSync(path.join(root,'modules/marketing/reference/templates.json'),JSON.stringify(document,null,2)+'\n');
console.log('MARKETING_TEMPLATE_IDENTITIES_EXPORTED '+document.templates.length);
