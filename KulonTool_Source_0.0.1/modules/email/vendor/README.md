# 邮件渲染内核来源快照

来源：`C:\Users\Administrator\Desktop\windows-email-builder`；导入日期：2026-10-28。
仅复制下列22个文件；未复制server、AI、产品数据、配置、日志、运行时或控制令牌。
schema.js保留空价/未知原价为null，并传递显式产品描述；compiler.js和medical-template.js支持当前邮件的描述覆盖（包含清空）。其余文件在初次导入时字节不改。
三处适配由导入工具重复生成，锚点变化则拒绝导入；展示及业务适配器放在上层。
签名清单仅用于识别旧渲染器key，不代表已完成账号映射或给员工授权。

| 文件 | 来源 SHA256 | 副本 SHA256 |
|---|---|---|
| core/compiler.js | 947167c7429831675192d30228b91c44c392be67b5c0178cae16d89108746ebd | 6658689eeebd82cac8d6d41a0a32256e0c5163f836f722033f80f533dc40757f |
| core/schema.js | 66f416cb8aee319f3f404f09199f3af915be40d3e9299dddfa9a5acdf0a05cf5 | 6bf2cca796083a76794cb6606002132430613359d4fc2ae6066eb1f606f598f5 |
| core/templates.js | 0386a3866caf214f2ea152954d1e2ba1034d939d6a613ecc2937c05b9bdeb88b | faeb5969a681de5b1b2ab29f4aa3bac4381db18ec24460aec46aace6ac5eeb53 |
| core/salespeople.js | 022c97015ab173efd9eb6744b7d251a2d4c507ef71c13da9e6779c2471cf40bd | 022c97015ab173efd9eb6744b7d251a2d4c507ef71c13da9e6779c2471cf40bd |
| core/email-compat.js | 2d6388cc81907c65818599a0d65857b5bbad975edcfe3d0fdd68215949d73a03 | 2d6388cc81907c65818599a0d65857b5bbad975edcfe3d0fdd68215949d73a03 |
| core/compatible-signature.js | b0bcdbe7a1afca5e63619298a7f7e18ba4b56d70effb843f84e975722a3f8f73 | b0bcdbe7a1afca5e63619298a7f7e18ba4b56d70effb843f84e975722a3f8f73 |
| core/email-export.js | 210564daa418ea75b6cb6b8a990c4ed28a232bdf667931997f9f6fff9cf756f3 | 210564daa418ea75b6cb6b8a990c4ed28a232bdf667931997f9f6fff9cf756f3 |
| core/medical-template.js | 315b224adb7c15105daba0433c1f0c4bb2c5bda494e4593966b62d53e0c42882 | d5376de2d38860292bd6b44e0912f48ed47b51bfbbf5b6bb05a1e4f6e457b6d6 |
| core/adaptor-template.js | 4ff7cc3374683236392b1613c07d7aba2343efa713a694cfeb5c22cbac46f7d5 | 4ff7cc3374683236392b1613c07d7aba2343efa713a694cfeb5c22cbac46f7d5 |
| core/charger-template.js | 05f3bad1713614ef64042e74e2474966853e6f9fb7b31e9bc2fc34f6f0a5a38d | 05f3bad1713614ef64042e74e2474966853e6f9fb7b31e9bc2fc34f6f0a5a38d |
| core/din-rail-template.js | ed7cdd39effc690d14e96ce63fa80ea86b4481889c9bdb11216ab82ff3912d81 | ed7cdd39effc690d14e96ce63fa80ea86b4481889c9bdb11216ab82ff3912d81 |
| core/display-template.js | 0c2491fb820d4bba781735ab25eed91485b8709c997da010340a41d4b6b08ff8 | f5b6f55ac4748c05e33a6587303e500d0ff232dc19eebf12f34ce2406c59ba8e |
| core/enclosed-template.js | 2ef4d0627f802e97fae2df2a408857f93c59f83ba2e2699c9881cf940fd27fd3 | 2ef4d0627f802e97fae2df2a408857f93c59f83ba2e2699c9881cf940fd27fd3 |
| core/grow-light-template.js | 2dd99085f6c8e2532a95b3eadb14bf2a217a2a99dc1c13670632107ff62fd3ed | a6d6ac47fb9a531b8de835a101102252947f87584766024d2674d70b380a8235 |
| core/indoor-led-template.js | da796eccad54b5bb4978cec25dd29b9bcc6234f5c81a664cca51a0391c86e3d0 | 2ba55b1c6512e45609e2ac04f70030ae5ad0747a8e3e55145e72466c9010df25 |
| core/inverter-template.js | 69c20de0671492c0cec6afb8652724eddc913abb7e1899e27ac2aadb03a46152 | 3d63088d168a06fe9853d100d3ea0799dcb96d5a74c15edd40d17945d2c11738 |
| core/knx-template.js | 843dedcbebde6a43c0f5d9ceb40cffffc161f07ae513b70935a6c2daf96dae36 | 843dedcbebde6a43c0f5d9ceb40cffffc161f07ae513b70935a6c2daf96dae36 |
| core/outdoor-led-template.js | 1f610426f68bac883872f2bd5b8603f494f443194794ec275c71019e04279ba3 | a6f3d2c4549f3a6f7124e31abeca3373186b514bffa8263ca35330705835f004 |
| core/pcb-template.js | b5ee42007e86e6f076b28bdc87b6e95279ef71e1df59394b40641605f5e3e4a4 | 82d79c3657a81039bc153b2a34b7f9d7cdcea3efa28abdb05dc7eb6c11861571 |
| core/rainproof-template.js | c81dba30b9c087a599fbcb88d4338971a864d4f5cce43e48069bd5c31b5c2396 | ad9d6928150f42f5c2783525717650b64353793c57c37605bc90d6489c62f63b |
| core/security-power-template.js | a3a7f7d92f7ffe581be24994b49bbbf6e1529bf804eb07cd3896b42cabe4ddc6 | a3be969024e5afc34d9770ee94c5ecd14fbe6446b511bccdf39af740c6fe1ee6 |
| core/signage-template.js | 10dad6077da726c211bb508cba12de188f148fc2b280717ec09af5268f6ff67f | 9e3890d7f3a400619485567dc97004837cd95a1a500c02eb85aba2f9d0e93398 |

2026-11-03 本地模板更新：按截图改名与调整明星系列，增加圆形工矿灯模板；UDP 保留空位。templates.js 为本地定制，compiler.js 与 medical-template.js 同步支持新模板、系列标题及多行产品。上表保留原始来源哈希并更新副本哈希。重新导入旧上游会覆盖这些定制，需先合并本地变更。

2026-11-03 产品布局修复：共用布局与通用商务布局按数量平衡分行（4、3+2、3+3、4+3、4+4），文字区自然撑高，删除各专题的固定产品文字高度；仅图片区保留适量对齐高度。schema.js 提供共用分行函数。UDP 既有空位保留。

2026-11-03 官网全量复查后补齐 UDP-200-4.2 默认产品，取消显示屏模板的 UDP 空位。UDP 标准型号按官方规格书核实，保留原来源哈希，更新本地副本哈希。

2026-11-03 图片复核：显示屏 UHP 推荐从 UHP-1000-12 调整为官网显示屏方案中的 UHP-200-4.2。

2026-11-09 修复：classic-brand 补齐 defaults 块（此前切到该模板会清空 CTA 按钮文字导致按钮消失）；medical-template.js 的 mailto 链接在取不到业务员邮箱时回退 sales@kulon.com。上表保留原始来源哈希并更新副本哈希。
