# 模型服务接入

从受信任的检出运行 Harness。正式内核生成器无需模型服务。服务端配置由验收方管理，保存在候选仓库之外。角色的 `provider` 对应注册表键名。以下片段只展示注册表，完整示例见 [agent_demo.py](../../examples/agent_demo.py)。

```json
{
  "providers": {
    "amd-chat": {
      "protocol": "chat",
      "model": "gpt-4.1",
      "base_url": "https://llm-api.amd.com/Unified/v1",
      "stream": true,
      "max_tokens": 1024,
      "retries": 2
    },
    "local": {
      "protocol": "ollama",
      "model": "qwen3:8b",
      "base_url": "http://127.0.0.1:11434",
      "stream": false
    }
  }
}
```

| protocol | 自动追加到 base_url 的路径 | 增量响应 |
|---|---|---|
| chat | /chat/completions | OpenAI SSE，要求终态、usage 和 [DONE] |
| responses | /responses | OpenAI SSE，使用最终完整 response |
| anthropic | /messages | Anthropic Messages，合并工具参数片段 |
| ollama | /api/chat | Ollama 原生 NDJSON，必须有 done 和输入输出计数 |
| codex | /responses | Codex CLI 单轮，经本地隔离代理固定使用 SSE |

支持本机兼容的 OpenAI 服务。例如本机服务暴露 `/v1/chat/completions` 时，把 `protocol` 设为 `chat`，`base_url` 设为 `http://127.0.0.1:8000/v1`。模型 ID 必须与服务目录完全一致。默认输出上限 2048 token。运行时还按任务剩余预算收紧上限，按实际输入和输出用量计费。用量缺失、拒答、截断、未声明的工具或无效参数均不能触发本地操作。流式响应在整轮校验结束后才交付。工具请求只交由 Harness 的能力白名单处理。

## 凭证与连接

AMD 仅允许 HTTPS 的 `llm-api.amd.com` 默认端口。运行前通过服务管理器注入 `AMD_LLM_API_KEY` 和 `AMD_LLM_USER`。宿主代理在发往 AMD 的请求中分别添加 `Ocp-Apim-Subscription-Key` 和 `user`。配置文件、命令行及提示词不应携带密钥。仅允许的其他目标是本机回环地址，回环请求不添加凭证。代理拒绝重定向，错误输出不含响应正文。遇到 429 时，按数值型 Retry-After 秒数或指数退避重试，最多五次且受当前截止时间限制。断线由运行时按任务检查点处理。

Codex CLI 需要 Linux、bubblewrap、可用的用户命名空间及 PATH 中的 `codex`。每轮在独立的网络和挂载命名空间中运行 `codex exec`，使用空白临时 HOME、只读策略、临时会话和禁用的原生工具。仅挂载转发固定 Responses 请求的 Unix 套接字，宿主提供认证。提示词要求模型只返回包含 text 和 calls 的 JSON。CLI 的原生工具列表在转发前清空，仓库文件、宿主登录态和插件配置不挂载。模型兼容性仍取决于其 Responses 格式及 JSON 指令遵循能力。

## 最小探测

```bash
python3 -B -m harness.providers --probe --protocol chat \
  --base-url https://llm-api.amd.com/Unified/v1 --model gpt-4.1 --stream
python3 -B -m pytest -q tests/test_providers.py
```

第一条命令仅发送合成提示词和 echo 函数定义，检查模型是否请求 echo(7)，不会执行函数或读取仓库内容。第二条只用本机回环测试，包括实际安装的 Codex CLI 与本地合成 Responses 服务。请在网络策略允许外发相应源码和任务信息的前提下，才将在线服务用于实际开发任务。

## 2027-01-02 接入核验

AMD Unified 的 `GET /Unified/v1/models` 返回 84 个不重复模型 ID。环境中配置的五个模型逐字匹配目录，均通过 Chat SSE 的最小工具请求。表中只列一次请求的总 token 数，不能用于比较模型质量或判断工程任务是否成功。

| 环境中配置的模型 | echo(7) | token |
|---|---|---:|
| gemini-3.8-flash | 通过 | 88 |
| gemini-4-argon | 通过 | 103 |
| gemini-4-carbon | 通过 | 103 |
| gemini-4-hydrogen | 通过 | 127 |
| gemini-4-neon | 通过 | 167 |

另测 `gpt-4.1` 的 Chat 和 Responses，流式及非流式均通过，流式请求分别为 60 和 55 token。目录中存在 `Claude-Haiku-4-5`，实际 `POST /Unified/v1/messages` 的流式及非流式请求均为 HTTP 403。该账号在此路径的 Anthropic 接入未通过，不据此推断其他账号、端点或模型的可用性。Ollama、Anthropic 的消息转换和 Codex CLI 的隔离转发仅通过本机协议测试。

本机脱敏证据位于 `/tmp/harness-managed-9YJebH/`，包括 `catalog.json`、`probe-targets.jsonl`、`probe-remaining.jsonl`。这些临时记录不随仓库分发。
