# 🏥 智能医疗管家平台

> **Intelligent Medical Consultation Platform** — An AI-powered healthcare assistant built with multi-agent orchestration, advanced RAG, and a knowledge graph.

<p align="center">
  <strong>以AI医生Agent为核心的新一代智能医疗咨询系统 · v3.4.0</strong><br>
  多Agent协同 · 高级RAG检索 · Neo4j知识图谱 · ML模型训练 · 全链路可观测性
</p>

<p align="center">
  <a href="https://github.com/zgsddzwj/intelligent_consultation/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/zgsddzwj/intelligent_consultation/ci.yml?branch=main&label=CI&style=flat-square" alt="CI Status" /></a>
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Vite-6-646CFF?style=flat-square&logo=vite&logoColor=white" alt="Vite" />
  <img src="https://img.shields.io/badge/Neo4j-Knowledge_Graph-008CC1?style=flat-square&logo=neo4j&logoColor=white" alt="Neo4j" />
  <img src="https://img.shields.io/badge/Docker-K8s-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/License-MIT-yellow?style=flat-square" alt="License" />
  <img src="https://img.shields.io/github/last-commit/zgsddzwj/intelligent_consultation?style=flat-square&label=Last%20Commit" alt="Last Commit" />
  <img src="https://img.shields.io/github/repo-size/zgsddzwj/intelligent_consultation?style=flat-square&label=Repo%20Size" alt="Repo Size" />
</p>

---

## 🖼️ 项目预览

<p align="center">
  <img src="./index_page.png" alt="智能医疗管家平台 - 首页" width="900" />
</p>

<details>
<summary><strong>📸 截图说明</strong></summary>

> 上图为平台首页（患者门户），展示 AI 智能问诊界面，支持：
> - **流式对话** — 实时打字效果，逐字输出 AI 回复
> - **思考过程面板** — 可折叠的思考步骤展示，支持多步骤累加
> - **Markdown 渲染** — 加粗、列表、表格、代码块等格式化输出
> - **快捷问题入口** — 一键发起常见健康咨询
> - **信息来源追溯** — 展示 RAG 检索引用的知识来源

</details>

---

## 📑 目录

- [✨ 项目亮点](#-项目亮点)
- [🏗️ 系统架构](#️-系统架构)
- [🎯 核心特性](#-核心特性)
- [🛠️ 技术栈](#️-技术栈)
- [🚀 快速开始](#-快速开始)
- [📁 项目结构](#-项目结构)
- [🧠 ML模型训练](#-ml模型训练)
- [🧪 测试体系](#-测试体系)
- [🔄 CI/CD 流水线](#-cicd-流水线)
- [📚 文档索引](#-文档索引)
- [🤝 参与贡献](#-参与贡献)
- [📈 Roadmap](#-roadmap)
- [⚖️ 合规声明](#️-合规声明)

---

## ✨ 项目亮点

**为什么值得关注这个项目？**

| 维度 | 说明 |
|------|------|
| 🤖 **生产级多Agent架构** | 基于 LangGraph 编排的 4 个专业 Agent（医生/健康管家/客服/运营），含意图分类、风险评估、状态缓存、工作流可视化 — 不是简单的单轮 chatbot |
| 🔍 **企业级RAG流水线** | 混合检索（BM25 + 向量 + 语义 + 知识图谱）→ BGE-Reranker 重排序 → ML 二次排序，完整的结构化文档解析与语义缓存 |
| 📊 **医疗知识图谱** | Neo4j 构建的专业医疗图谱，支持实体识别、关系推理、Cypher 查询缓存，前端力导向图可视化 |
| ⚡ **极致性能工程** | 多级缓存（L1 LRU + L2 Redis）、LLM 连接池 + 批量推理、检索栈全局单例、事件循环零阻塞设计 |
| 👁️ **全链路可观测性** | Prometheus 指标 + 告警状态机（normal→pending→firing）+ Profiler（p50/p95/p99）+ Langfuse LLM 追踪 |
| 🔐 **安全合规设计** | JWT + RBAC、防重放攻击、审计日志脱敏、Fernet 数据加密、Prompt 安全审查（幻觉检测/有害内容过滤） |
| 🏗️ **云原生就绪** | Docker Compose 一键启动、完整 K8s 配置、GHCR 镜像自动构建、Trivy 漏洞扫描、K8s probes（health/ready/live） |
| 💅 **现代化前端** | React 18 + TypeScript 5.7（strict + `no-explicit-any`）+ Vite 6（无循环分包），路由级懒加载、Zustand 5 集中认证与会话状态、TanStack Query v5、统一浅色设计系统、响应式布局 |

---

## 🏗️ 系统架构

```mermaid
graph TB
    subgraph Frontend["🖥️ 前端 (React + TypeScript)"]
        UI[患者门户 / 医生工作台 / 知识图谱 / 管理后台]
    end

    subgraph Backend["⚙️ 后端 (FastAPI)"]
        MW[中间件层<br/>认证 / 限流 / 响应包装 / 追踪]
        ORCH[Agent编排器<br/>LangGraph]

        subgraph Agents["🤖 多Agent系统"]
            DA[医生Agent]
            HA[健康管家Agent]
            CA[客服Agent]
            OA[运营Agent]
        end

        subgraph Knowledge["🧠 知识层"]
            RAG[高级RAG<br/>BM25 + 向量 + 语义 + KG]
            KG[Neo4j知识图谱]
            ML[ML模型<br/>意图分类 / 排序 / 相关性]
        end

        LLM[LLM服务<br/>连接池 / 降级 / 批量推理]
    end

    subgraph Infra["💾 基础设施"]
        PG[(PostgreSQL)]
        RD[(Redis)]
        MV[(Milvus)]
        N4[(Neo4j)]
        MN[(MinIO)]
    end

    subgraph Obs["📊 可观测性"]
        PROM[Prometheus]
        LF[Langfuse]
    end

    UI --> MW --> ORCH
    ORCH --> Agents
    DA --> RAG
    DA --> KG
    DA --> ML
    Agents --> LLM
    RAG --> MV
    KG --> N4
    MW --> PG
    MW --> RD
    Backend --> PROM
    LLM --> LF
```

---

## 🎯 核心特性

| 特性 | 描述 |
|------|------|
| **🤖 多Agent协同** | 基于 LangGraph 编排的专业分工 Agent 系统，支持状态缓存、执行统计、工作流可视化 API |
| **🔍 高级RAG** | 混合检索（BM25+向量+语义+KG）、多路召回、BGE-Reranker 重排序、结构化文档解析、语义缓存 |
| **📊 医疗知识图谱** | 基于 Neo4j 构建的专业医疗图谱，支持实体识别、关系推理、意图分类与 LRU 查询缓存 |
| **🧠 ML模型训练** | 生产级 ML 流水线：SVM 意图分类、相关性评分、排序优化、集成学习重排，GridSearchCV 调优 |
| **👁️ 全链路监控** | Prometheus 指标 + 告警规则引擎 + 性能剖析器(p50/p95/p99) + Langfuse LLM 追踪 |
| **💅 现代化前端** | React 18 + TypeScript 5.7 + Vite 6，代码分割懒加载、Zustand 5 + TanStack Query v5、统一浅色主题设计系统、响应式布局 |
| **🔐 企业级安全** | JWT 认证（生产强制开启）、RBAC 权限、资源归属校验、防重放攻击、审计日志脱敏、数据加密 |
| **⚡ 极致性能** | 多级缓存(L1 LRU + L2 Redis)、连接池、批量推理、慢查询自动检测 |

---

## 🛠️ 技术栈

<details>
<summary><strong>📦 后端技术栈</strong></summary>

| 类别 | 技术 |
|------|------|
| **核心框架** | Python 3.11+, FastAPI 0.115+, Uvicorn 0.34+ |
| **AI/LLM** | LangChain 0.3, LangGraph 0.2, OpenAI SDK (Sync+Async), 硅基流动 SiliconFlow (Chat/Embedding/Vision 统一接入), Higress AI 网关 (多 Provider 路由/负载均衡/故障转移) |
| **RAG & 搜索** | Milvus (向量库), BM25, FlagEmbedding (Reranker), Jieba 分词 |
| **知识图谱** | Neo4j (含 APOC 插件) |
| **数据存储** | PostgreSQL 15 (业务), Redis 7 (缓存, 同步+异步双客户端), SQLAlchemy 2.0 (`DeclarativeBase` + `select()` API + timezone-aware UTC), MinIO (对象存储) |
| **文档处理** | PDFPlumber, MinerU, PaddleOCR |
| **机器学习** | Scikit-learn (SVM/随机森林/梯度提升), GridSearchCV 调优 |
| **监控告警** | Prometheus Client + 自定义告警规则引擎 + Profiler 性能剖析 |
| **安全** | JWT + 防重放攻击 + 审计日志 + HMAC 签名验证 |
| **工程化** | 统一响应包装、增强限流中间件、请求校验中间件、优雅关闭 |

</details>

<details>
<summary><strong>🎨 前端技术栈</strong></summary>

| 类别 | 技术 |
|------|------|
| **框架** | React 18 + TypeScript 5.7 + Vite 6 |
| **UI 组件** | Ant Design 5 |
| **状态管理** | Zustand 5 (`subscribeWithSelector` + `devtools` + `persist` + 集中式 `useAuthStore`) |
| **数据获取** | @tanstack/react-query 5（管理后台全面迁移，无与 Axios 叠加重试） |
| **可视化** | react-force-graph-2d (知识图谱力导向图，`ResizeObserver` 自适应容器) |
| **路由** | React Router DOM 6 (路由级懒加载) |
| **设计系统** | CSS 变量、统一浅色主题、骨架屏、响应式布局、ESLint 9 Flat Config（`no-explicit-any: error`） |

</details>

<details>
<summary><strong>☁️ 部署 & 基础设施</strong></summary>

| 类别 | 技术 |
|------|------|
| **容器化** | Docker + Docker Compose |
| **编排** | Kubernetes (完整 K8s 配置) |
| **AI 网关** | Higress (多 LLM Provider 路由/认证/限流/可观测性) |
| **CI/CD** | GitHub Actions (代码质量/测试/性能/构建/发布全流程) |
| **镜像仓库** | GHCR (GitHub Container Registry) |
| **安全扫描** | Trivy 漏洞扫描 |

</details>

---

## 🚀 快速开始

### 环境要求

- Docker & Docker Compose（推荐）
- 或 uv + Node.js 18+（本地开发）
  - 安装 uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`

### 方式一：Docker 一键启动（推荐）

```bash
# 1. 克隆项目
git clone https://github.com/zgsddzwj/intelligent_consultation.git
cd intelligent_consultation

# 2. 配置环境变量
cp backend/.env.example backend/.env
# 编辑 backend/.env，至少配置 SILICONFLOW_API_KEY

# 3. 启动全部服务
chmod +x scripts/start.sh && ./scripts/start.sh
# 或: docker-compose up -d

# 4. 初始化数据（首次运行）
cd backend
uv run python scripts/setup/init_all.py
uv run python scripts/ml/train_ml_models.py
```

### 方式二：本地开发

```bash
# 后端
cd backend
uv sync
cp .env.example .env  # 配置 API Key
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8088

# 前端
cd frontend
npm install
npm run dev  # http://localhost:3000（dev代理默认转发到 localhost:8088，可通过 .env 的 VITE_API_PROXY_TARGET 覆盖）
```

### 最小可运行配置

| 场景 | 所需服务 | 说明 |
|------|----------|------|
| **仅问答** | 后端 + LLM API Key | 基础问答可用，无 RAG/知识图谱时会提示 |
| **完整能力** | + Neo4j + Milvus + Redis + PostgreSQL | RAG 检索、知识图谱、缓存、数据持久化全部启用 |

### 访问地址

| 服务 | 地址 |
|------|------|
| 前端问诊界面 | http://localhost:3000 |
| 医生工作台 | http://localhost:3000/doctor |
| 知识图谱可视化 | http://localhost:3000/knowledge-graph |
| 后端 API | http://localhost:8088 |
| API 文档 (Swagger) | http://localhost:8088/docs |
| 健康检查 | http://localhost:8088/health |
| Prometheus 指标 | http://localhost:8088/metrics |
| Neo4j 浏览器 | http://localhost:7474 |

---

## 📁 项目结构

```
intelligent_consultation/
├── backend/                          # 后端服务 (FastAPI)
│   ├── app/
│   │   ├── agents/                   # 多 Agent 系统 (LangGraph 编排)
│   │   │   ├── orchestrator.py       #   Agent 编排器 (状态缓存/指标/可视化)
│   │   │   ├── doctor_agent.py       #   医生 Agent
│   │   │   ├── health_manager_agent  #   健康管家 Agent
│   │   │   ├── customer_service_*    #   客服 Agent
│   │   │   ├── operations_agent.py   #   运营分析 Agent
│   │   │   └── tools/                #   Agent 工具集 (RAG/KG/诊断)
│   │   ├── api/                      # API 层 (咨询/Agent/知识/用户/图片)
│   │   │   ├── v1/                   #   业务路由
│   │   │   └── middleware/           #   中间件 (认证/限流/压缩/响应包装/校验)
│   │   ├── common/                   # 公共模块 (异常/加密/追踪/RBAC)
│   │   ├── database/                 # 数据库 (PostgreSQL 连接池/慢查询监控)
│   │   ├── infrastructure/           # 基础设施 (缓存/监控/限流/重试/仓储)
│   │   ├── knowledge/                # 知识层
│   │   │   ├── rag/                  #   高级 RAG 系统 (混合检索/重排序)
│   │   │   ├── graph/                #   Neo4j 知识图谱
│   │   │   └── ml/                   #   ML 模型 (意图分类/排序/相关性)
│   │   ├── models/                   # SQLAlchemy 数据模型
│   │   ├── services/                 # 业务服务层
│   │   │   └── llm_service.py        #   LLM 服务 (连接池/降级/批量推理/语义缓存)
│   │   ├── utils/                    # 工具类 (安全/验证/日志)
│   │   └── main.py                   # 应用入口 (优雅启动/K8s probes)
│   ├── scripts/                      # 管理脚本（按用途分类）
│   │   ├── setup/                   #   系统初始化与验证
│   │   ├── data/                    #   数据获取与加载
│   │   ├── kg/                      #   知识图谱导入
│   │   ├── ml/                      #   ML 模型训练
│   │   └── maintenance/             #   运维与测试
│   ├── tests/                        # 测试套件 (单元/集成/性能)
│   ├── pyproject.toml               # Python 依赖与项目配置 (uv 管理)
│   └── uv.lock                      # uv 依赖锁文件
├── frontend/                         # 前端应用 (React + Vite)
│   └── src/
│       ├── pages/                    # 页面 (患者门户/医生工作台/知识图谱/管理)
│       ├── components/               # 通用组件 (表格/对话框/骨架屏/聊天)
│       ├── services/                 # API 服务层 (统一响应/SSE 流式)
│       ├── stores/                   # Zustand 状态管理
│       └── App.tsx                   # 应用布局 (代码分割/懒加载)
├── data/                             # 数据目录 (种子/外部/示例数据)
├── docs/                             # 详细文档 (架构/指南/规范)
├── k8s/                              # Kubernetes 部署配置
│   └── higress/                      #   Higress AI 网关配置
├── scripts/                          # 启动/运维 Shell 脚本
│   ├── deploy_higress.sh             #   Higress 部署脚本
│   └── undeploy_higress.sh           #   Higress 卸载脚本
├── .github/workflows/                # CI/CD 工作流
├── docker-compose.yml                # Docker Compose 编排
└── README.md                         # 项目说明
```

---

## 🧠 ML模型训练

```bash
cd backend

# 训练所有模型
uv run python scripts/ml/train_ml_models.py

# 仅训练指定模型
uv run python scripts/ml/train_ml_models.py --model intent

# 使用自定义数据目录
uv run python scripts/ml/train_ml_models.py --data-dir ./data/training

# 输出详细报告
uv run python scripts/ml/train_ml_models.py --verbose
```

---

## 🧪 测试体系

```bash
cd backend

# 单元测试 + 覆盖率
uv run pytest tests/unit/ -v --cov=app --cov-report=html

# 集成测试
uv run pytest tests/integration/ -v

# 性能基准测试
uv run pytest tests/ -k benchmark -v

# 并行测试
uv run pytest tests/unit/ -n auto --timeout=60
```

---

## 🔄 CI/CD 流水线

GitHub Actions 全流程自动化 (`.github/workflows/ci.yml`)：

| Stage | 说明 |
|-------|------|
| **Code Quality** | black / isort / flake8 / mypy / bandit 安全扫描 |
| **Backend Test** | 单元测试 + 集成测试 + 覆盖率报告 |
| **Frontend Test** | ESLint + TypeScript 类型检查 + 构建验证 |
| **Performance** | 性能基准测试 |
| **Build Images** | Docker 镜像构建 + Trivy 漏洞扫描 |
| **Release** | 语义化版本发布 (SemVer) + 自动 Changelog |

---

## 📚 文档索引

| 文档 | 说明 |
|------|------|
| [快速开始指南](docs/QUICKSTART.md) | 快速启动和配置 |
| [部署文档](docs/DEPLOYMENT.md) | 部署方式和环境配置 |
| [架构文档](docs/ARCHITECTURE.md) | 系统架构设计 |
| [RAG 使用指南](docs/RAG_GUIDE.md) | RAG 系统使用指南 |
| [知识图谱指南](docs/KNOWLEDGE_GRAPH_GUIDE.md) | KG 操作与维护 |
| [优化指南](docs/OPTIMIZATION_GUIDE.md) | 系统性能优化 |
| [Higress 集成指南](docs/HIGRESS_GUIDE.md) | Higress AI 网关配置与使用 |
| [问题排查记录](docs/TROUBLESHOOTING.md) | 典型问题根因分析与解决方案 |
| [更新日志](CHANGELOG.md) | 各版本变更记录 |
| [日志指南](docs/LOGGING.md) | 日志查看与排查 |
| [贡献指南](docs/CONTRIBUTING.md) | 参与项目贡献 |

---

## 🤝 参与贡献

欢迎任何形式的贡献！请阅读 [贡献指南](docs/CONTRIBUTING.md) 了解如何提交 Bug 报告、功能建议或 Pull Request。

```bash
# Fork 后开发流程
git clone https://github.com/<your-username>/intelligent_consultation.git
cd intelligent_consultation
git checkout -b feat/your-feature
# ... 开发 ...
git commit -m "feat: 你的功能描述"
git push origin feat/your-feature
# 在 GitHub 上创建 Pull Request
```

---

## 📈 Roadmap

### ✅ 已完成
- [x] 多 Agent 协同系统 (LangGraph) + 状态缓存 + 执行统计
- [x] 高级 RAG 检索管道 + 语义缓存
- [x] Neo4j 知识图谱 + LRU 查询缓存
- [x] ML 模型训练流水线 + 版本管理
- [x] 前端 UI 全面美化 + 代码分割懒加载
- [x] 多级缓存系统 (L1+L2)
- [x] LLM 服务连接池 + 智能降级 + 批量推理
- [x] 监控告警引擎 + 性能剖析器
- [x] 企业级安全体系 (防重放/审计/加密)
- [x] 完整 CI/CD 流水线 (代码质量/测试/扫描/发布)
- [x] 知识图谱实时更新机制（事件驱动 + CRUD API + 审计日志）
- [x] 多模态诊断能力增强（图像分类 + 结构化报告 + KG 关联）
- [x] Kubernetes 资源配置完善（NetworkPolicy + ServiceMonitor + HPA/PDB + ResourceQuota + PriorityClass）
- [x] 生产就绪加固：认证强制开启、越权访问修复、事件循环去阻塞、测试套件全绿
- [x] Higress AI 网关集成：多 LLM Provider 统一路由、负载均衡、故障转移、认证限流、可观测性
- [x] 2026-10 专项优化 6 项：工具重试机制失效修复、移除咨询尾部无效 LLM 调用（token 成本减半）、限流中间件移入线程池并抵御伪造 IP、admin 端点移出事件循环、嵌入客户端连接池复用、导出报告防 OOM
- [x] 2026-12 深度重构 8 项：全栈依赖升级（FastAPI 0.115+/Pydantic 2.9+/SQLAlchemy 2.0.50+/OpenAI 1.50+/LangChain 0.3/Vite 6/ESLint 9/Zustand 5/TS 5.7）、ESLint 9 Flat Config 迁移、tsconfig ES2023 升级、Repository 层 SQLAlchemy 2.0 select() API 迁移、LLM 服务引入 AsyncOpenAI 双客户端、Redis 服务新增异步客户端+双连接池
- [x] 2026-12 轻量优化 6 项：后端分层清理无用导入（agents / API / 公共 / database / knowledge / services / infrastructure / utils）、Prompt 安全守卫输出审查正则改为模块级预编译、Vite 预构建声明懒加载路由重依赖（react-markdown / remark-gfm / react-force-graph-2d）避免开发时二次预构建刷新
- [x] 2026-12 全仓深度重构 9 项：后端中间件栈顺序/追踪上下文复位/鉴权豁免/原生 `GZipMiddleware`/统一 `get_client_ip` 与 `verify_ops_token`、统一 `health_probes`（兼容 Higress 与 K8s readiness 503）/断路器半开单探针/事务与仓储脱敏、通用线程安全 `TTLLRUCache`/多层与语义缓存修复/大小写不敏感 XSS 净化、Langfuse v4 `end_span` 与秒级 flush 适配/`LLMService` 冷却锁与连接池释放、Cypher 参数化与标识符校验/`BaseAgent._format_history` 复用/上下文 `tiktoken` 缓存、RAG `score_and_sort` 修复/`RAGTool` 延迟初始化/`MinerUClient` 会话复用与 Zip Slip 防护；前端集中式 `useAuthStore`/消除 Axios+ReactQuery 9× 叠加重试/消除 Vite 循环分包、SSE EOF 兜底与流代际防护/语音组件生命周期加固、主题一致性与 `KnowledgeGraph` `ResizeObserver` 容器适配
- [x] 2026-12 现代化深度优化 15 项：后端升级 SQLAlchemy 2.0 `DeclarativeBase` + timezone-aware UTC 时间戳、新增泛型 `ThreadSafeSingleton` 加固 Milvus/ASR/TTS 单例、Pydantic v2 `CORS_ORIGINS` 逗号分隔与 JSON 双格式解析、知识图谱构图拆分为纯函数 `GraphAccumulator` 并异步化查询、抽取统一嵌套 JSON 解析与魔数 MIME 图片编码工具 `llm_parsers.py`、`AIDescriptionGenerator`/`MinerUClient` 非阻塞 I/O 与会话复用、`MultiRetrieval` 共享线程池、统一中文分词模块 `text_utils.py` 并去重免责声明、补充 `test_modern_utils.py`（后端全量 **88 passed, 1 skipped**）；前端移除冗余 ESLint v8 包并启用 `@typescript-eslint/no-explicit-any: error`、管理后台 `DataManagement`/`SecuritySettings`/`SystemMonitoring`/`UserManagement` 全面迁移至 TanStack Query v5、抽离纯函数 `messageParser.ts`、语音动画迁入全局 CSS 与 hover 类替代 JS 突变、`App.tsx` 复用 `NotFoundView` 与完善折叠态头像无障碍按钮

### 📋 规划中
- [ ] 移动端 App (React Native / Flutter)
- [ ] 更多垂类医疗模型支持
- [ ] 国际化 (i18n) 多语言支持
- [ ] 联邦学习隐私保护方案

---

## ⚖️ 合规声明

> ⚠️ **本系统仅提供医疗信息参考，不替代医生诊断和治疗，具体医疗方案请遵医嘱。**

---

## 📄 许可证

[MIT License](LICENSE) — Copyright © 2025-2026 WangJian

---

<div align="center">

**⭐ 如果这个项目对你有帮助，请给一个 Star！⭐**

Made with ❤️ by 智能医疗管家团队

</div>
