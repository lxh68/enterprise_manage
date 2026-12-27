"""Freeze the original editor layout/styles, removing unapproved AI and external entrypoints."""
import argparse
import hashlib
import re
from pathlib import Path


def import_layout(source, destination):
    public = source.resolve() / 'public'
    destination = destination.resolve()
    if source.resolve() == destination or source.resolve() in destination.parents or destination in source.resolve().parents:
        raise ValueError('do not write into source')
    names = ('marketing-email-builder.html', 'marketing-email-builder.css',
             'vendor/html-to-image.js', 'vendor/html-to-image.LICENSE')
    inputs = {name: (public / name).read_bytes() for name in names}
    html = inputs[names[0]].decode('utf-8-sig').split('  <!-- AI Generator Drawer/Modal -->')[0]
    if not html.rstrip().endswith('</main>'):
        raise ValueError('upstream layout boundary changed')
    html = re.sub(r'    <div class="header-actions">.*?</div>',
                  '    <div id="environment-banner" role="status">正在连接邮件模块…</div>', html, flags=re.S)
    html = re.sub(r'<button\b[^>]*(?:data-ai-field|class="btn-field-ai")[^>]*>.*?</button>', '', html, flags=re.S)
    html = re.sub(r'      <label>模板图片公网地址.*?</label>', '', html, flags=re.S)
    html = html.replace('/marketing-email-builder.css', './editor.css')
    html = html.replace('<div id="email-preview"></div>',
                        '<iframe id="email-preview" title="邮件内容预览" sandbox="allow-same-origin" referrerpolicy="no-referrer" style="width:100%;min-height:1200px;border:0;"></iframe>')
    html += '\n<script src="./vendor/html-to-image.js"></script>\n<script type="module" src="./editor.js"></script>\n</body>\n</html>\n'
    html = '\n'.join(line.rstrip() for line in html.splitlines()) + '\n'
    destination.mkdir(parents=True, exist_ok=True)
    outputs = {'index.html': html.encode('utf-8'), 'editor.css': inputs[names[1]],
               'vendor/html-to-image.js': inputs[names[2]], 'vendor/html-to-image.LICENSE': inputs[names[3]]}
    for name in (*outputs, 'SOURCE.md'):
        if (destination / name).exists():
            raise FileExistsError(name)
    for name, value in outputs.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
    lines = ['# 邮件编辑器布局来源', '', '原布局/CSS及本地html-to-image来自原邮件项目；交互控制器通过新Python契约重接。',
             '删除AI入口/设置/弹窗、示例外跳、目录外跳和员工自由设置素材根地址。预览为无脚本沙箱iframe。',
             '导入日期：2026-10-28。保留html-to-image许可证。不复制原AI控制器。', '', '| 来源 | SHA256 |', '|---|---|']
    lines.extend(f'| {name} | {hashlib.sha256(raw).hexdigest()} |' for name, raw in inputs.items())
    lines.extend(['', '| 副本 | SHA256 |', '|---|---|'])
    lines.extend(f'| {name} | {hashlib.sha256(raw).hexdigest()} |' for name, raw in outputs.items())
    (destination / 'SOURCE.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args()
    import_layout(args.source, args.destination)
