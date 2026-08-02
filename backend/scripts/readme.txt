============================================================
backend/scripts/ - 工具脚本目录
============================================================

【文件夹作用】
存放数据库初始化、种子数据导入、批量分析等运维脚本。
init_db.py 与 seed_data.py 在系统首次启动时会自动执行。

【文件说明】
- init_db.py             初始化数据库表结构（首次启动自动执行）
- seed_data.py           导入种子演示数据（12家完整示例企业+行业基准，首次启动自动执行）
- import_real_data.py    批量导入本地MD&A真实数据（扫描CNRDS目录导入企业列表，--analyze可批量分析）
- batch_analyze_2025.py  2025年真实LLM批量分析脚本（DeepSeek+Qwen+GLM三模型，断点续传）

【典型用法】
  python scripts/init_db.py                              # 初始化数据库
  python scripts/seed_data.py                            # 导入种子数据
  python scripts/import_real_data.py                     # 导入CNRDS真实企业列表
  python scripts/import_real_data.py --analyze           # 导入并mock模式批量分析
  python scripts/batch_analyze_2025.py                   # 2025年真实LLM批量分析（需API Key）
  set MAX_NEW_COMPANIES=200 && python scripts/batch_analyze_2025.py
