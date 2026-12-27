"""Open the source desktop client against the isolated loopback dev service."""
import argparse
import json
import os
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))

WORKSPACE = SOURCE.parent / 'docs' / 'handover-audit' / 'stage3-workspace'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root', type=Path, default=WORKSPACE / 'procurement-local-dev')
parser.add_argument('--port', type=int, default=18765)
parser.add_argument('--prefill-stdin', action='store_true')
parser.add_argument('--logistics-profile', choices=('sales', 'buyer'), help='Use a separate local logistics role window')
args = parser.parse_args()
ROOT = args.root.resolve()
if not ROOT.is_relative_to(WORKSPACE.resolve()) or not 1024 <= args.port <= 65535:
    parser.error('Use a local port and an isolated root inside stage3-workspace')
if not (ROOT / '.kulon-isolated-service.json').is_file():
    raise RuntimeError('Start the isolated procurement development service first')
client_root = ROOT
if args.logistics_profile:
    if args.port != 18767 or ROOT.name != 'logistics-p0-local-dev':
        parser.error('Use a logistics profile with the local logistics development service')
    os.environ['KULONTOOL_LOCAL_DEV_INSTANCE'] = 'logistics-' + args.logistics_profile
    client_root = ROOT / 'client-profiles' / args.logistics_profile

os.environ.update(
    KULONTOOL_SERVICE_URL=f'http://127.0.0.1:{args.port}',
    KULONTOOL_DATA_DIR=str(client_root / 'client-data'),
    KULONTOOL_BUSINESS_ROOT=str(client_root / 'client-files'),
    KULONTOOL_SHARED_ROOT=str(client_root / 'client-unused'),
    LOCALAPPDATA=str(client_root / 'client-local'),
    WEBVIEW2_USER_DATA_FOLDER=str(client_root / 'client-local' / f'webview2-{os.getpid()}'),
)

from controlled_entry import configure_client

configure_client()

# The source test edition reports 0.0.2; this development launcher advertises
# the matching local source capability without modifying release metadata.
import version

version.APP_VERSION = '3.0.59'
version.APP_VERSION_TUPLE = (3, 0, 59, 0)

from main import main

initial_credentials = None
if args.prefill_stdin:
    credentials = json.load(sys.stdin)
    initial_credentials = (credentials['username'], credentials['password'])
elif args.logistics_profile:
    username = f'logistics_{args.logistics_profile}_demo'
    credentials = ROOT / 'LOCAL-DEV-LOGISTICS-ROLES.txt'
    for line in credentials.read_text(encoding='utf-8-sig').splitlines():
        name, separator, password = line.partition(': ')
        if separator and name == username and password:
            initial_credentials = (username, password)
            break
    if initial_credentials is None:
        raise RuntimeError(f'本地联调账号 {username} 缺少登录凭证')

main(initial_credentials=initial_credentials)
