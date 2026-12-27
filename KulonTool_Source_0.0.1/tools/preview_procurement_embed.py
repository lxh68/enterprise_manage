"""Local, synthetic WebView smoke probe; never connects to a live service."""
import tkinter as tk
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules.procurement.desktop import ProcurementDesktop
from modules.procurement.domain import PAGES


class ProbeClient:
    token = 'local-probe-only'
    username = 'local-probe'

    def call(self, operation, body=None):
        if operation == 'procurement.info':
            from modules.procurement.domain import PAGES
            return {'module': 'procurement', 'pages': PAGES, 'actor': self.username}
        if operation == 'procurement.list':
            return {'page': body['page'], 'items': [], 'total': 0, 'status': 'development'}
        raise ValueError('Probe operation is not available')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--page', choices=PAGES, default='demands')
    page = parser.parse_args().page
    root = tk.Tk()
    root.title('KULON 采购内嵌页面验证')
    root.geometry('1100x700')
    host = tk.Frame(root)
    host.pack(fill='both', expand=True)
    module = ProcurementDesktop(host, ProbeClient(), page)
    root.after(2200, lambda: module.view.eval_js_with_callback(
        "document.querySelector('h1')?.textContent === " + json.dumps(PAGES[page], ensure_ascii=True),
        lambda value: print('PAGE_RENDERED', page, value, flush=True)))
    def finish():
        module.close()
        root.after(500, root.destroy)

    root.after(3600, finish)
    try:
        root.mainloop()
    finally:
        if module.server is not None:
            module.close()


if __name__ == '__main__':
    main()
