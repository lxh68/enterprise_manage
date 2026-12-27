# UI 规范

### 原生桌面

沿用工作台主题、组件和语义色。Tk 设计令牌采用 Microsoft YaHei UI，间距档位为 4、8、12、16、24。主色、背景、表面、边框、危险及禁用状态从当前主题获取，浅色与深色分别验证。页面切换和目录刷新应保留仍可使用的编辑状态。[设计令牌](../../KulonTool_Source_0.0.1/ui/design_tokens.py) · [样式适配](../../KulonTool_Source_0.0.1/ui/design_styles.py) · [主题运行时](../../KulonTool_Source_0.0.1/ui/theme_runtime.py)

### 内嵌页面

工作台负责导航，模块填充宿主给出的可用区域。采购和物流优先复用既有 Vue 组件、Element Plus、已有字体图标和页面变量。共享主题的修改应核对所有使用者；模块专属规格放在模块页。例如发货页使用品牌色 `#00865E`，原生桌面仍按当前主题取色。[采购基础样式](../../KulonTool_Source_0.0.1/modules/procurement/frontend/src/style.css) · [物流图标映射](../../KulonTool_Source_0.0.1/modules/logistics/frontend/src/logistics-icons.css) · [发货设计规格](../modules/logistics/shipment.md)

### 验证

使用桌面宿主或等效实际可用视口核对：标题和字段可读、焦点和禁用状态明确、可写与只读视图一致、空数据和错误反馈可见。对于列表详情页，检查窄窗口换行、独立滚动、固定操作栏和附件预览。验收记录注明视口、业务状态及样例来源；截图入库前脱敏。
