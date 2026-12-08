# 🎛️ mcp-tap

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![License](https://img.shields.io/badge/License-MIT-green)
![Protocol](https://img.shields.io/badge/Protocol-MCP-orange)
![Deps](https://img.shields.io/badge/runtime%20deps-0-brightgreen)

**MCP 通信流量调试器 —— 透明代理 stdio MCP server，实时看清每一帧 JSON-RPC**

A transparent stdio proxy that renders your MCP server's JSON-RPC traffic live — arguments, responses, latency — with session recording & replay. Zero runtime dependencies.

[为什么需要](#-为什么需要) · [快速开始](#-快速开始) · [工作原理](#-工作原理) · [English](#english)

</div>

---

## 🤔 为什么需要

调试 MCP server 时你是不是也遇到过：

- 客户端报 "Connection closed"，但 server 明明没崩——**中间到底发生了什么**？
- 工具被调用了，参数是什么、耗时多少、返回了什么——**只有模型看得见**？
- 官方 inspector 是个 Web UI，想快速看一眼通信流还要起浏览器？

`mcp-tap` 把自己插进客户端和 server 之间：**stdout 永远是干净的 MCP 通道**（数据面零改动），调试信息全部走 stderr：

```
⏺ 录制中 → session.jsonl
🔗 mcp-tap 已接入: python -m my_server  (Ctrl+C 退出)
  0.42s → REQ initialize
  0.44s ← OK  12ms → protocolVersion=2024-11-05 ...
  0.51s → REQ tools/list
  0.52s ← OK  8ms → 7 tools: echo, health, query_holiday ...
  1.20s → REQ tools/call get_holidays(year=2026)
  1.35s ← OK  148ms → {"year": "2026", "holidays": [{...
  2.10s → REQ tools/call bad_tool(name=x)
  2.11s ← ✗ error -32602: Invalid arguments...
```

## 🚀 快速开始

```bash
git clone https://github.com/kyrenbo/mcp-tap.git
cd mcp-tap && pip install -e .

# 透明代理任意 stdio MCP server
mcp-tap -- python -m your_mcp_server --your-args

# 录制会话
mcp-tap --record session.jsonl -- python -m your_mcp_server

# 查看录制摘要（含请求耗时统计：按 id 配对请求/响应，平均/最慢/Top3）
mcp-tap --summary session.jsonl

# 摘要以 JSON 输出（机器可读，agent 解析友好）
mcp-tap --summary session.jsonl --json

# 只渲染关心的帧（子串过滤，录制仍全量不丢数据）
mcp-tap --filter tools/call -- python -m your_mcp_server
```

**接入 AI 客户端**（让 Claude Desktop / Qoder 等经由 tap 启动你的 server）：

```json
{
  "mcpServers": {
    "my-server": {
      "command": "mcp-tap",
      "args": ["--", "python", "-m", "your_mcp_server"]
    }
  }
}
```

退出后在客户端日志里会看到：`剪贴板……`不对，是 `录制完成: session.jsonl`。

## 🎬 录制与回放

```bash
mcp-tap --summary session.jsonl
# 帧数: 42  时长: 8.3s
# 方法分布:
#   initialize      x1
#   tools/call      x18
#   tools/list      x2
#   notifications/* x21
```

JSONL 每行一帧（含相对时间戳/方向/原始报文），可直接喂给脚本做离线分析或按时间差回放。

### 真回放（--replay）

把录制的会话原样重放给目标 server——回归测试语义：server 改动后重放历史会话，每个请求「仍有响应」这个契约不能破：

```bash
# 录制历史会话 → 改动 server → 回放验证
mcp-tap --replay session.jsonl -- python -m your_mcp_server
# 回放完成: 5 帧  有响应 5
# 退出码契约：无响应/未送达 → 1；全部正常 → 0
mcp-tap --replay session.jsonl --json -- python -m your_mcp_server   # 机器可读摘要
```

- 只重放 C->S 帧（S->C 是 server 输出，重放无意义）
- 按 id 等待每个请求的响应（`--per-request-timeout` 可调，默认 10s）
- 通知（无 id）直接重放不需等待；server 提前退出标记「未送达」

## ⚙️ 工作原理

```
客户端 stdin ──→ [stdin 线程] ──→ asyncio 队列 ──┐
                                                 │ 解析→渲染(stderr)→录制
客户端 stdout ←────────────────── tap ←──────────┘
                                                 ↑
server stdout ──────────────────────────────────┘
server stdin  ←──────────────── tap
```

- **透明第一原则**：看不懂的行也原样转发，绝不吞帧、绝不改写；stdout 只承载 MCP 数据
- **stdin 线程泵**：Windows Proactor loop 不支持 `connect_read_pipe`（我们踩过：WinError 6 句柄无效），所以 stdin 用专用阻塞读线程 + 线程安全队列——双平台稳定
- **零运行时依赖**：解析/渲染/录制/代理全部标准库实现；`mcp` SDK 仅测试时需要
- **EOF 级联**：客户端关 stdin → tap 立刻关 server stdin → 全链路干净退出（这里是新手最容易死锁的地方，我们的端到端测试抓过）

## 🧪 开发与测试

```bash
pip install -e .[dev]
pytest tests/ -q   # 13 个测试，含端到端：真实 MCP server 经 tap 完成协议全链路
```

端到端测试用一个零依赖的 `fixtures/echo_server.py` 走真实 stdio 协议——`initialize → tools/list → tools/call`，并断言录制文件完整、stdout 未被调试信息污染。

## ⚠️ 已知边界

- 仅支持 stdio 传输（HTTP 传输的 server 请用官方 inspector）
- 录制文件包含**完整明文报文**——如果 server 处理敏感数据，请妥善保管录制文件

## 📄 许可证

[MIT](LICENSE)

---

<a id="english"></a>
## English

**mcp-tap** is a transparent stdio proxy for MCP servers that renders live JSON-RPC traffic (requests, responses, latency) to stderr — while stdout stays a clean MCP channel. Supports session recording to JSONL and summary inspection.

```bash
mcp-tap -- python -m your_mcp_server
```

Built with zero runtime dependencies after we hit two real platform walls: Windows Proactor loop doesn't support `connect_read_pipe` (solved with a stdin thread pump), and EOF cascading (client closes → tap must close server stdin or the whole pipe deadlocks).

MIT licensed.
