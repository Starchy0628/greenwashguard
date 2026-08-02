============================================================
backend/app/api - API路由层
============================================================

【文件夹作用】
定义所有HTTP REST接口和SSE流式推送端点。
所有接口统一前缀 /api，由 FastAPI 自动注册到主应用。

【文件说明】
- stream_analysis.py    【核心】SSE流式分析接口（GET /api/analysis/stream）
- pdf_analysis.py       PDF上传分析接口（POST /api/pdf/analyze，支持multipart/form-data）
- analysis.py           分析结果查询接口（POST /api/analysis/query、GET /api/analysis/{id}/result 等）
- dashboard.py          仪表盘数据接口（/api/dashboard/top10、/metrics、/risk-threshold）
- companies.py          企业查询接口（/search、/{id}、/{id}/trend、/{id}/sentences/all、/market/trend、/industry/trend）
- watchlist.py          关注列表接口（GET/POST/DELETE /api/watchlist）

【接口前缀】
- /api/analysis        流式分析与结果查询
- /api/pdf             PDF上传分析
- /api/dashboard       仪表盘
- /api/companies       企业查询
- /api/watchlist       关注列表

【主要SSE事件】
- status / phase       阶段切换与状态更新
- progress             进度百分比
- model_classified     单句分类完成（含三模型标签、投票结果、置信度）
- result               最终分析结果（含GW指数、语句列表）
- analysis_error       错误事件（含phase、retryable、fallback字段）
- done                 流结束事件（status=success/error）
