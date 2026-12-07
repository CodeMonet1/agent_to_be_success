from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from agent_lab.labs.workflow import DOCUMENTS

server = FastMCP("research-knowledge")


class SearchResult(BaseModel):
    ids: list[str]


class SourceResult(BaseModel):
    source_id: str
    text: str


@server.tool()
def search_sources(query: str = Field(min_length=1, max_length=160)) -> SearchResult:
    """查询用于研究报告的固定样例库，返回可进一步读取的来源编号。"""
    return SearchResult(ids=[key for key, text in DOCUMENTS.items() if query in text])


@server.tool()
def read_source(source_id: Literal["SRC-01", "SRC-02"]) -> SourceResult:
    """根据来源编号取得原文。"""
    return SourceResult(source_id=source_id, text=DOCUMENTS[source_id])


if __name__ == "__main__":
    server.run(transport="stdio")
