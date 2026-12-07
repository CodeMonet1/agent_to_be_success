from agent_lab.labs import async_read, capstone, context, evaluation, mcp_experiment, model_budget, reliability, retrieval, state_memory, streaming, structured, team, tool_loop, workflow


LABS = {
    "L01": (async_read.AsyncInput, async_read.run),
    "L02": (model_budget.BudgetInput, model_budget.run),
    "L03": (structured.PromptInput, structured.run),
    "L04": (workflow.GraphInput, workflow.run_graph),
    "L05": (workflow.MergeInput, workflow.run_reducer),
    "L06": (workflow.RouteInput, workflow.run_routing),
    "L07": (tool_loop.ToolInput, tool_loop.run),
    "L08": (streaming.StreamInput, streaming.run),
    "L09": (mcp_experiment.McpInput, mcp_experiment.run),
    "L10": (context.ContextInput, context.run),
    "L11": (state_memory.CheckpointInput, state_memory.run_checkpoint),
    "L12": (state_memory.MemoryInput, state_memory.run_memory),
    "L13": (retrieval.SourceInput, retrieval.run_ingest),
    "L14": (retrieval.SearchInput, retrieval.run_vector),
    "L15": (retrieval.SearchInput, retrieval.run_hybrid),
    "L16": (retrieval.EvidenceInput, retrieval.run_evidence),
    "L17": (retrieval.WikiInput, retrieval.run_wiki),
    "L18": (team.TeamInput, team.run_supervisor),
    "L19": (team.TeamInput, team.run_handoff),
    "L20": (team.TeamInput, team.run_send),
    "L21": (team.TeamInput, team.run_subgraph),
    "L22": (team.PlanInput, team.run_plan),
    "L23": (evaluation.EvalInput, evaluation.run_regression),
    "L24": (evaluation.EvalInput, evaluation.run_metrics),
    "L25": (evaluation.TraceInput, evaluation.run_trace),
    "L26": (reliability.OpsInput, reliability.run_access),
    "L27": (reliability.OpsInput, reliability.run_approval),
    "L28": (reliability.OpsInput, reliability.run_queue),
    "L29": (reliability.OpsInput, reliability.run_model_route),
    "L30": (reliability.OpsInput, reliability.run_load),
    "L31": (reliability.OpsInput, capstone.compare),
    "L32": (reliability.OpsInput, capstone.final_demo),
}

PERSISTENT_LABS = {
    "L11": "checkpoints", "L12": "memory", "L13": "library", "L17": "library",
    "L26": "exercises", "L27": "exercises", "L28": "jobs", "L30": "load", "L32": "exercises",
}
