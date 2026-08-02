============================================================
backend/app/schemas - 数据校验模型层
============================================================

【文件夹作用】
Pydantic v2数据模型，用于API请求参数校验和响应数据序列化。

【文件说明】
- __init__.py    Python包标识，集中定义所有Schema模型
                 （企业、分析记录、语句、仪表盘、关注列表等响应模型）

【主要Schema类】
- CompanyResponse / CompanySearchResult  企业信息响应
- AnalysisRecordResponse                 分析记录响应（GW指数、风险等级等）
- SentenceResponse                       语句级分类结果响应
- Top10Item / DashboardMetrics           仪表盘Top10与统计指标
- WatchlistItemResponse                  关注列表项响应
- SearchQuery / AnalysisQuery            请求参数模型
- PaginatedResponse                      分页响应包装
