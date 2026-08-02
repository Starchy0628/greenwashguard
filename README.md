# 谛观 GreenwashGuard — 企业漂绿风险智能监测平台

基于三异构大语言模型多数投票机制的 A 股上市公司漂绿监测平台

> 参考论文：*How Environmental Courts Inhibit Corporate Greenwashing—Evidence from Heterogeneous LLM Measures*
> 注：该论文作为为团队成员

---

## 快速开始

### 环境要求

- **Python 3.10+**（必需）
- 浏览器：Chrome / Edge / Firefox 最新版
- **Node.js 不需要**（前端已预构建，开箱即用）

### 一键启动（Windows）

**双击** **`鼠标双击启动.vbs`**

- 无黑框、无控制台窗口，完全静默后台启动
- 自动检查环境、安装依赖、初始化数据库
- 启动完成后自动打开浏览器
- 访问地址：[http://localhost:8000](http://localhost:8000)

> 首次启动会自动安装Python依赖，可能需要1-2分钟，请耐心等待。

---

## 核心功能

| 功能              | 说明                                                                  |
| ----------------- | --------------------------------------------------------------------- |
| 股票名称/代码分析 | 输入A股股票名称或代码，自动分析最新年报MD\&A中的环境语句              |
| GW漂绿指数        | 企业语调相对行业基准的正向偏离，数值越高漂绿风险越大                  |
| 多模型投票        | DeepSeek + Qwen + GLM 三模型独立判断后多数投票（三异构集成融合）      |
| 中国风险地图      | ECharts中国地图，按省份展示A股上市公司及漂绿分布                      |
| 风险企业Top10     | GW指数排名前十的企业卡片展示                                          |
| 语句级追溯        | 查看每句话的多模型原始分类、投票结果、情感分                          |
| 关注列表          | 服务端数据库持久化关注企业（Watchlist 表 + /api/watchlist），随时查看 |
| Mock离线模式      | 无需API Key即可体验完整流程                                           |

---

## 技术栈

| 层级   | 技术                                                               |
| ------ | ------------------------------------------------------------------ |
| 前端   | Vue 3 + Vite + Pinia + Naive UI + ECharts + Tailwind CSS（预构建） |
| 后端   | FastAPI + SQLAlchemy 2.0 + Pydantic v2 + Uvicorn（单端口托管前端） |
| 数据库 | SQLite / PostgreSQL（生产）                                        |
| AI模型 | DeepSeek + Qwen + GLM 三模型多数投票                               |
| 数据源 | CNRDS CMDA数据库（2012-2025年A股年报MD\&A文本）                    |

---

## 技术文档

详细的技术路线、算法设计、实验结果、部署说明请参阅 [技术文档.md](技术文档.md)，包含：

1. 项目概述
2. 技术路线与系统架构
3. 核心算法与关键技术细节
4. 数据来源与合法性声明
5. 技术攻关脉络
6. 实验设计技术量化指标
7. 数据模型
8. API接口
9. 前端架构
10. 部署指南
11. 项目文件结构
12. LLM批量分析结果
13. 落地可行性分析
14. 边界声明与未来改进方向

---

## 项目结构

```
greenwashguard/
├── 鼠标双击启动.vbs          一键静默启动（推荐，双击运行）
├── 启动管理(vbs调用).py        Python启动管理器（VBS内部调用，勿直接双击）
├── README.md             本文档
├── 技术文档.md            详细技术设计文档
├── 数据来源说明.txt       CNRDS等数据来源合法性声明
│
├── backend/              FastAPI后端
│   ├── app/              应用代码（API、服务、模型、配置）
│   ├── scripts/          工具脚本（数据建设+批量分析）
│   ├── tests/            单元测试
│   ├── data/             行业分类、省份映射等数据文件
│   └── requirements.txt  Python依赖
│
├── frontend/             Vue 3前端
│   ├── dist/             预构建产物（直接使用）
│   └── src/              源代码（开发者用）
│
└── data/                 （可选）本地MD&A文本数据
    └── CMDA_管理层讨论与分析_ALL/   CNRDS MD&A文本（按需放置）
```

---

## 开发者指南

### 手动启动（调试）

```bash
cd backend
pip install -r requirements.txt
copy .env.example .env
python -m uvicorn app.main:app --reload --port 8000
# 浏览器访问 http://localhost:8000
```

### 前端开发（需Node.js 18+）

```bash
cd frontend
npm install
npm run dev      # 开发服务器 http://localhost:5173
npm run build    # 重新构建到 dist/
```

### 运行测试

```bash
cd backend
python -m pytest tests/ -v
```

### 环境变量

在 `backend/.env` 中配置（首次启动自动从`.env.example`创建）：

- `APP_MODE=mock`：离线演示，无需API Key，使用本地真实MD\&A文本+关键词规则
- `APP_MODE=real`：调用真实LLM，需配置 `DEEPSEEK_API_KEY`、`QWEN_API_KEY`、`GLM_API_KEY`（必需）
- `MDA_ROOT`：本地MD\&A文本目录，默认 `data/CMDA_管理层讨论与分析_ALL`

### 批量分析脚本

```bash
# 导入CNRDS真实企业列表
python scripts/import_real_data.py

# mock模式批量分析所有年份
python scripts/import_real_data.py --analyze

# 2025年真实LLM批量分析（需API Key，支持断点续传）
python scripts/batch_analyze_2025.py
# 限制本次处理企业数
set MAX_NEW_COMPANIES=200 && python scripts/batch_analyze_2025.py
```

---

## 常见问题 （FAQ）

**Q: 双击启动后浏览器没打开？**
A: 手动访问 [http://localhost:8000](http://localhost:8000) 即可

**Q: 提示端口被占用？**
A: 在任务管理器中结束 python/pythonw 进程后重新启动。

**Q: 需要联网吗？**
A: Mock模式完全离线可用（需本地MD\&A文本）。真实LLM模式需要联网调用API。

---

## 备注事项

- 默认Mock模式无需API Key，使用关键词规则+本地真实MD\&A文本进行分析
- 真实模式需配置DeepSeek、Qwen、GLM 三个模型 API Key（三模型多数投票，均必需）
- 金融类、ST/\*ST/PT公司按论文方法论剔除在分析范围外
- 每个子文件夹均有`readme.txt`说明文件用途（参赛要求）
