"""Native-side adapter; the existing KULON Client owns login and TLS credentials."""


class EmailRemote:
    def __init__(self, client):
        self.client = client

    def bootstrap(self):
        return self.client.call('email.bootstrap')

    def products(self, **filters):
        return self.client.call('email.products', filters)

    def prepare(self, payload):
        return self.client.call('email.prepare', payload)


MODULE = {'module_id': 'email', 'title': '邮件生成器', 'permission': 'tab.email',
          'contract_version': 'email-v1', 'requires': ('embedded-webview', 'email.bootstrap'),
          'enabled_by_default': True}
