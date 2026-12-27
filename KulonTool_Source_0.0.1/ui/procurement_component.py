from modules.procurement.desktop import ProcurementDesktop
from ui.embedded_component import EmbeddedComponent


class ProcurementComponent(EmbeddedComponent):
    namespace = 'procurement'
    title = '采购'
    open_module = ProcurementDesktop
