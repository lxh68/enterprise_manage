# Apollo 背调与联系方式

在「新客开发 → 客户洞察」中，点击「分析客户」旁的「Apollo 背调」，再点击「查询企业资料」。系统按当前客户官网域名调用 Apollo Company Enrichment，展示查询时间以及 Apollo 返回的企业名称、行业、规模、地点等字段。查询需要服务端 Key 开通 `api/v1/organizations/enrich` 权限，可能消耗额度。已保存的结果可以直接打开。企业查询无需先完成客户分析。

部署时须同步更新桌面客户端及受控服务。服务端配置方式见下文。接口说明见 [Apollo Company Enrichment](https://docs.apollo.io/reference/organization-enrichment)。

## 联系人

「新客开发 → 客户洞察 → Apollo 联系方式」对已分析并达到最低匹配分的客户开放。业务员按官网域名搜索采购、供应链和工程岗位，最多查看 5 位候选人。选择其中一人并确认后，才请求其工作邮箱。系统保存同公司域名的邮箱及查询状态，客户洞察可复制邮箱。

受控服务从 `APOLLO_API_KEY` 或 `KULONTOOL_APOLLO_KEY_FILE` 读取凭据。`APOLLO_BASE_URL` 使用官方地址 `https://api.apollo.io`。`APOLLO_MINIMUM_COMPANY_SCORE` 默认 75，范围 0–100。`APOLLO_MAX_PEOPLE_PER_COMPANY` 默认 5，范围 1–5。Apollo Key 需要 People Search 与 People Enrichment 两项权限。

联系人搜索按 Apollo 文档为 0 点。获取邮箱可能产生费用，界面逐人确认。本流程使用工作邮箱，不启用个人邮箱、电话或多供应商补全。邮箱请求结果不确定时保留待核对状态，避免重复扣额。

使用 `tests/test_marketing_apollo.py` 和 `tests/test_marketing_embedded.py` 做回归，测试使用模拟响应。
