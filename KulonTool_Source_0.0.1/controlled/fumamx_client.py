"""Desktop facade. No application Secret or Fumamx network client is used."""
import base64
import hashlib
from pathlib import Path
from controlled.client import get_client, RemoteError


class RemoteFumamx:
    def __init__(self, settings=None, *, app_secret=None, **kwargs):
        self.reload_settings(settings, app_secret=app_secret)

    def reload_settings(self, settings=None, *, app_secret=None):
        self.settings = dict(settings or {})
        self.entered_secret = app_secret

    def clear_token_cache(self):
        pass

    @property
    def enabled(self):
        return bool(self.settings.get('enabled') and self.settings.get('app_id'))

    def _call(self, name, body=None):
        try:
            return get_client().call('fumamx.' + name, body)
        except RemoteError as exc:
            return None, str(exc)

    def test_connection(self):
        result = self._call('test', {'settings': self.settings, 'secret': self.entered_secret})
        self.entered_secret = None
        return bool(result[0]), result[1]

    def list_customers(self, **kwargs):
        return self._call('customers')

    def list_customer_contacts(self, customer_key_id, **kwargs):
        return self._call('contacts', {'customer_key_id': customer_key_id})

    def fetch_product_image(self, model, bill_code, *, cache_dir='', force_refresh=False):
        result, message = self._call('image', {'model': model, 'bill_code': bill_code, 'force_refresh': force_refresh})
        if result is None:
            return None, message
        import config
        directory = Path(cache_dir) if cache_dir else Path(config.LOCAL_USER_DIR) / 'product_images'
        directory.mkdir(parents=True, exist_ok=True)
        raw = base64.b64decode(result['content'], validate=True)
        # Pillow detects image content without trusting server filenames or paths.
        from PIL import Image
        import io
        with Image.open(io.BytesIO(raw)) as image:
            suffix = '.png' if image.format == 'PNG' else '.jpg'
        target = directory / (hashlib.sha256(raw).hexdigest() + suffix)
        if not target.exists():
            with target.open('xb') as stream:
                stream.write(raw)
        return str(target), message


def install_credentials(namespace):
    def settings():
        record = get_client().call('fumamx.settings')
        return {'enabled': record['enabled'], 'app_id': record['app_id']}
    def marker():
        return 'service-managed' if get_client().call('fumamx.settings')['secret_configured'] else ''
    def save(value, **kwargs):
        if 'app_secret' in kwargs:
            if not (store(kwargs['app_secret']) if kwargs['app_secret'] else clear()):
                return False
        return bool(get_client().call('fumamx.save_settings', {'settings': value}))
    def store(value):
        return bool(get_client().call('fumamx.save_secret', {'secret': value}))
    def clear():
        return bool(get_client().call('fumamx.clear_secret'))
    namespace.update(load_shared_fumamx_settings=settings, save_shared_fumamx_settings=save,
        load_app_secret=marker, load_shared_app_secret=marker, load_secret=marker,
        store_app_secret=store, store_shared_app_secret=store, store_secret=store,
        delete_app_secret=clear, delete_shared_app_secret=clear, delete_secret=clear)
