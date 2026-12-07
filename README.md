# Agent 工程训练场

以「可溯源、可审批的研究报告 Agent」为同一条学习主线。平台提供 8 个阶段、32 节中文课程和对应的实验。每课包含原理、流程、失败案例、练习、面试追问和验收。建议每周投入 12–15 小时，按阶段验收调整节奏。

## 本地运行

需要 Python 3.12、uv 和 Node.js 24。从项目根目录运行以下命令。

```powershell
uv sync --locked --python 3.12
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked uvicorn agent_lab.main:app --host 127.0.0.1 --port 15310
```

打开 [课程路线](http://127.0.0.1:15310/roadmap)、[第一课](http://127.0.0.1:15310/lessons/L01) 或 [研究报告工作台](http://127.0.0.1:15310/lessons/L32)。默认可直接运行离线实验。API 文档位于 [Swagger](http://127.0.0.1:15310/docs)。

开发 Vue 页面时，在两个终端分别运行 `uv run --locked uvicorn agent_lab.main:app --port 8000` 和 `npm --prefix frontend run dev`，然后打开 [Vite](http://127.0.0.1:5173)。实验记录与学习报告写入 `var/`，验收勾选保存在当前浏览器。

## 课程路线与参考映射

| 阶段 | 课程 | 验收 |
| --- | --- | --- |
| A | L01–L03 | 异步 I/O、模型指标、结构化输出与有界修复 |
| B | L04–L08 | LangGraph 状态与路由、Reducer、工具调用、SSE |
| C | L09–L12 | MCP stdio、上下文预算、检查点、记忆版本 |
| D | L13–L17 | 来源与版本、Qdrant、BM25/RRF、证据与 Wiki 实验 |
| E | L18–L22 | 监督者、移交、动态并行、子图和有限重规划 |
| F | L23–L25 | 40 条开发题、20 条保留题、评测和阶段轨迹 |
| G | L26–L30 | 报告权限、版本审批、租约、模型故障和并发 |
| H | L31–L32 | 架构对照与报告工作台 |

本地 `multi-agent` 的 17 课、注册表及运行器用于 B、C、E 阶段映射。其 lab、测试和 Compose 提供了 D、F、G、H 的实验参考。公开面试指南的路线、九个知识模块、简历和 STAR 节奏用于课程练习设计。指南的 Python 示例是 API 骨架，课程运行结果由本仓库重新验证。 [面试指南](https://github.com/bcefghj/ai-agent-interview-guide)

界面采用 UI UX Pro Max 的开发者工作台建议，以阶段侧栏和「课程说明 + 实验」配对布局支持阅读和操作。中文正文使用系统字体，所有启动所需的界面资产随构建产物提供。 [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill)

## 技术结构

```mermaid
flowchart TD
    Browser["Vue 3 · TypeScript · Vite"] --> API["FastAPI · Pydantic"]
    API --> Curriculum["课程注册表 · 32 课"]
    API --> Experiments["实验与事件流"]
    Experiments --> LangGraph["LangGraph · MCP Python SDK"]
    Experiments --> Retrieval["LlamaIndex · Qdrant · BM25 · RRF"]
    Experiments --> Eval["本地回归 · 可选 Ragas / DeepEval / Langfuse"]
    API --> Reports["研究报告 · 引用 · 修订 · 审批 · 导出"]
    Reports --> Storage["SQLite 或 PostgreSQL"]
    LangGraph --> Checkpoints["SQLite 或 PostgreSQL 检查点"]
    Experiments --> Redis["可选 Redis Stream 与限流实验"]
    Experiments --> DeepSeek["可选 DeepSeek 生成"]
    Reports --> DeepSeek
```

## 真实服务

- **DeepSeek**。把 `.env.example` 复制为 `.env`，填写 `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL` 与兼容地址。重启后，L02、L03、L07、L09、L17 和 L32 可选择真实模式。实验结果记录模式，调用前会提示费用。 [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/)
- **中文 Embedding 和重排序**。安装 `uv sync --locked --extra semantic`，配置 `LAB_QDRANT_URL`，并通过 `uv run --locked --extra semantic uvicorn agent_lab.main:app --port 15310` 启动。L14、L15 可使用 BGE 在 CPU 上编码和重排。首次加载需要取得模型权重。离线模式用 Qdrant 本地模式和模拟哈希向量。 [Qdrant](https://qdrant.tech/documentation/quickstart/)
- **PostgreSQL 与 Redis**。使用下方 Compose 扩展配置，或通过 `--extra services` 和 `.env.example` 连接自有服务。报告事务和 L11 检查点可写 PostgreSQL。L28 可用 Redis Stream 查询固定样例的事件并执行计数限流。
- **Ragas、DeepEval 与 Langfuse**。安装 `uv sync --locked --extra evaluation`。下列显式命令会向已配置的模型发送两条固定样例，可能计费。L25 配置 Langfuse 后可发送教学样例的阶段名、数量和耗时。 [Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/), [DeepEval](https://deepeval.com/docs/metrics-faithfulness), [Langfuse](https://langfuse.com/docs/observability/sdk/python/overview)

```powershell
uv run --locked --extra evaluation python -m agent_lab.judge ragas --output var/ragas-sample.json
uv run --locked --extra evaluation python -m agent_lab.judge deepeval --output var/deepeval-sample.json
```

## Docker 与验证

```powershell
docker compose up -d --build --wait
```

使用 PostgreSQL 和 Redis 的启动方式如下。

```powershell
docker compose -f compose.yaml -f compose.services.yaml up -d --build --wait
```

`LAB_PORT` 默认为 15310。开发服务已占用该端口时，可用 `$env:LAB_PORT = "15316"` 指定 Compose 端口。保留卷可在重启后恢复实验记录和待审报告。两种配置均面向本机教学访问。

```powershell
uv run --locked pytest -q
npm --prefix frontend run build
docker compose -f compose.yaml -f compose.services.yaml config --quiet
```

GitHub Actions 执行确定性回归与 Vue 类型检查和构建。真实评审由命令或页面显式触发。评测、演示与面试说明见 [作品验证记录](docs/portfolio.md)。
