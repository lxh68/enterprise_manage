from modules.logistics.desktop import LogisticsDesktop
from ui.embedded_component import EmbeddedComponent


class LogisticsComponent(EmbeddedComponent):
    open_module = LogisticsDesktop
    namespace = 'logistics'
    title = '物流'

    def setup(self, parent):
        super().setup(parent)
        self.host.bind('<<LogisticsLoadFailed>>', self.show_load_error)

    def show_load_error(self, _event):
        self.status.configure(text='物流页面加载失败，请刷新工作台后重试。')
        self.status.pack(before=self.host, fill='x', padx=16, pady=12)
