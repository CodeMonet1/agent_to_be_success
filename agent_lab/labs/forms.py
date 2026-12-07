def select(name: str, label: str, default: str, options: dict[str, str]) -> dict:
    return {"type": "select", "name": name, "label": label, "default": default, "options": options}


def number(name: str, label: str, default: int, minimum: int, maximum: int) -> dict:
    return {"type": "number", "name": name, "label": label, "default": default, "min": minimum, "max": maximum}


FORMS = {
    "L04": [select("scenario", "实验场景", "compare", {"compare": "正常状态流转", "missing": "资料不存在"})],
    "L05": [select("scenario", "实验场景", "compare", {"compare": "对比 Reducer", "overwrite": "复现并发写入冲突"})],
    "L06": [
        select("scenario", "实验场景", "compare", {"compare": "第二轮找到证据", "budget": "检索预算耗尽"}),
        number("max_attempts", "最大检索轮次", 3, 1, 5),
    ],
    "L07": [select("scenario", "实验场景", "compare", {
        "compare": "搜索来源并读取",
        "invalid": "工具缺少参数",
        "failure": "资料读取失败",
        "duplicate": "重复调用",
    })],
    "L08": [
        select("scenario", "实验场景", "compare", {"compare": "实时输出草稿", "interrupted": "生成途中失败"}),
        number("interval_ms", "正文发送间隔（ms）", 150, 25, 800),
    ],
    "L09": [select("scenario", "实验场景", "compare", {"compare": "发现并使用 MCP 工具", "invalid": "调用参数校验失败"})],
    "L10": [
        select("scenario", "实验场景", "compare", {"compare": "上下文裁剪对比", "under-budget": "关键上下文超出预算"}),
        number("budget", "输入预算（估算 Token）", 180, 50, 800),
    ],
    "L11": [
        select("scenario", "实验场景", "compare", {
            "compare": "重开连接并恢复", "pause": "仅保存暂停任务", "resume": "恢复指定 Thread", "isolate": "查询其他 Thread",
        }),
        {"type": "text", "name": "thread_id", "label": "Thread ID（恢复指定任务时填写）", "default": "", "max": 32},
    ],
    "L12": [select("scenario", "实验场景", "compare", {
        "compare": "跨任务读写与用户隔离", "conflict": "拒绝旧版本更新", "delete": "删除后检索",
    })],
    "L13": [
        select("scenario", "实验场景", "compare", {"compare": "重复导入与版本对照", "invalid": "没有可读内容"}),
        {"type": "file", "name": "file_content", "label": "资料文件（选填，最多 1 MB）",
         "default": "", "accept": ".md,.txt,.pdf"},
    ],
    "L14": [
        select("scenario", "实验场景", "compare", {"compare": "Metadata 过滤与更新", "empty": "找不到指定来源"}),
        {"type": "text", "name": "query", "label": "检索问题", "default": "批准后的报告如何导出？", "max": 300},
    ],
    "L15": [
        select("scenario", "实验场景", "compare", {"compare": "比较各阶段排名", "empty": "无法提取查询词"}),
        {"type": "text", "name": "query", "label": "检索问题", "default": "批准后的报告如何导出？", "max": 300},
    ],
    "L16": [select("scenario", "实验场景", "compare", {
        "compare": "跨资料综合", "no-answer": "证据不足", "conflict": "资料冲突",
    })],
    "L17": [select("scenario", "实验场景", "compare", {"compare": "刷新受影响主题", "stale": "检查过时主题"})],
    "L18": [select("scenario", "实验场景", "compare", {"compare": "监督者调度", "failure": "研究员无证据"})],
    "L19": [select("scenario", "实验场景", "compare", {"compare": "逐角色移交", "failure": "移交条件失败"})],
    "L20": [select("scenario", "实验场景", "compare", {"compare": "并发与去重", "failure": "一条分支不可用"})],
    "L21": [select("scenario", "实验场景", "compare", {"compare": "投影子图输出", "failure": "子图无匹配资料"})],
    "L22": [
        select("scenario", "实验场景", "compare", {"compare": "尝试备用规划", "failure": "无备用路线"}),
        number("max_steps", "最大执行步骤", 4, 1, 6),
    ],
    "L23": [
        select("scenario", "实验场景", "compare", {"compare": "运行固定回归集", "regression": "模拟检索链路退化"}),
        select("split", "数据分组", "dev", {"dev": "开发集（40 条）", "acceptance": "保留验收集（20 条）"}),
    ],
    "L24": [
        select("scenario", "实验场景", "compare", {"compare": "比较召回和工具规则", "regression": "检索结果全部丢失"}),
        select("split", "数据分组", "dev", {"dev": "开发集（40 条）", "acceptance": "保留验收集（20 条）"}),
    ],
    "L25": [select("scenario", "实验场景", "compare", {"compare": "观察执行轨迹", "failure": "模拟检索空结果"})],
    "L26": [select("scenario", "实验场景", "compare", {"compare": "同会话与跨会话读取", "failure": "尝试访问其他会话报告"})],
    "L27": [select("scenario", "实验场景", "compare", {"compare": "修订后批准并导出", "failure": "拒绝稿件并限制导出"})],
    "L28": [select("scenario", "实验场景", "compare", {"compare": "租约过期后领取", "failure": "取消后尝试重新领取"})],
    "L29": [select("scenario", "实验场景", "compare", {"compare": "主模型正常", "failure": "模拟 429 后降级"})],
    "L30": [select("scenario", "实验场景", "compare", {"compare": "独立并发请求", "failure": "并发重复请求"})],
    "L31": [select("scenario", "实验场景", "compare", {"compare": "同资料对照", "failure": "证据不足时对照"})],
    "L32": [select("scenario", "实验场景", "compare", {"compare": "自动演示审批与导出", "failure": "自动演示拒绝导出"})],
}
LIVE_LESSONS = {"L02", "L03", "L07", "L09", "L17"}
SEMANTIC_LESSONS = {"L14", "L15"}
