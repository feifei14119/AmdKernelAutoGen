"""Text-only provider broker. No provider receives filesystem access or callable tools."""
import http.client
import json
import math
import shutil
import socket
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from .secrets import get, guard

AMD = "https://llm-api.amd.com/Unified/v1"
PATHS = {"chat":"/chat/completions", "responses":"/responses", "anthropic":"/messages",
         "ollama":"/api/chat", "codex":"/responses"}
LIMIT = 8 * 1024 * 1024


class ProviderError(ValueError):
    """Safe to display. Never wrap raw HTTP or subprocess output."""


def endpoint(config):
    if set(config) - {"protocol", "base_url", "model", "stream", "max_tokens", "retries"}:
        raise ProviderError("unknown provider option")
    proto = config["protocol"]
    if proto not in PATHS or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9:._/-]{0,159}", config["model"]):
        raise ProviderError("invalid provider or model")
    base = config["base_url"].rstrip("/")
    url = urlsplit(base)
    if (url.query or url.fragment or "@" in url.netloc or ".." in url.path
            or not re.fullmatch(r"[A-Za-z0-9_./-]*", url.path) or url.geturl() != base):
        raise ProviderError("invalid endpoint")
    amd = url.hostname == "llm-api.amd.com" and url.scheme == "https" and url.port in (443,None)
    local = url.hostname in {"localhost", "127.0.0.1", "::1"} and url.scheme in ("http", "https")
    if not (amd or local) or (proto == "ollama" and not local):
        raise ProviderError("endpoint outside approved boundary")
    if (type(config.get("stream", False)) is not bool or type(config.get("max_tokens", 2048)) is not int
            or config.get("max_tokens", 2048) < 1 or type(config.get("retries", 2)) is not int
            or not 0 <= config.get("retries", 2) <= 5):
        raise ProviderError("invalid provider limits")
    return url, amd


def _headers(amd):
    if not amd:
        return {}
    headers = {"Ocp-Apim-Subscription-Key":get("AMD_LLM_API_KEY"), "user":get("AMD_LLM_USER")}
    if not all(headers.values()):
        raise ProviderError("missing AMD credentials")
    return headers


def _obj(value):
    result = json.loads(value) if isinstance(value, str) else value
    if not isinstance(result, dict):
        raise ProviderError("invalid function arguments")
    return result


def _body(config, messages, tools):
    proto = config["protocol"]
    body = dict(model=config["model"], stream=config.get("stream", False))
    limit = config.get("max_tokens", 2048)
    functions = [x["function"] for x in tools]
    if proto == "chat":
        body.update(messages=messages, max_completion_tokens=limit)
        if tools:
            body["tools"] = tools
        if body["stream"]:
            body["stream_options"] = dict(include_usage=True)
    elif proto == "responses":
        items = []
        for m in messages:
            if m["role"] == "tool":
                items.append(dict(type="function_call_output", call_id=m["tool_call_id"], output=m["content"]))
            else:
                if m.get("content"):
                    items.append(dict(role=m["role"], content=m["content"]))
                for call in m.get("tool_calls", []):
                    items.append(dict(type="function_call", call_id=call["id"], **call["function"]))
        body.update(input=items, store=False, max_output_tokens=limit)
        if tools:
            body["tools"] = [dict(type="function", **f) for f in functions]
    elif proto == "anthropic":
        body.update(max_tokens=limit, messages=[])
        system = []
        for m in messages:
            if m["role"] == "system":
                system.append(m["content"])
                continue
            role = m["role"]
            if role == "tool":
                role = "user"
                blocks = [dict(type="tool_result", tool_use_id=m["tool_call_id"], content=m["content"])]
            else:
                blocks = [dict(type="text", text=m["content"])] if m.get("content") else []
                blocks.extend(dict(type="tool_use", id=c["id"], name=c["function"]["name"],
                                   input=_obj(c["function"]["arguments"])) for c in m.get("tool_calls", []))
            if body["messages"] and body["messages"][-1]["role"] == role:
                body["messages"][-1]["content"].extend(blocks)
            else:
                body["messages"].append(dict(role=role, content=blocks))
        if system:
            body["system"] = "\n".join(system)
        if tools:
            body["tools"] = [dict(name=f["name"], description=f.get("description",""),
                                  input_schema=f["parameters"]) for f in functions]
    elif proto == "ollama":
        names = {}
        history = []
        for m in messages:
            item = dict(role=m["role"], content=m.get("content") or "")
            if "tool_calls" in m:
                item["tool_calls"] = []
                for c in m["tool_calls"]:
                    f = c["function"]
                    names[c["id"]] = f["name"]
                    item["tool_calls"].append(dict(function=dict(name=f["name"], arguments=_obj(f["arguments"]))))
            if m["role"] == "tool":
                item["tool_name"] = names[m["tool_call_id"]]
            history.append(item)
        body.update(messages=history, options=dict(num_predict=limit))
        if tools:
            body["tools"] = tools
    return body


def _usage(d):
    if "total_tokens" in d:
        return d["total_tokens"]
    if "eval_count" in d:
        return d["prompt_eval_count"] + d["eval_count"]
    return d["input_tokens"] + d["output_tokens"] + d.get("cache_creation_input_tokens", 0) + d.get("cache_read_input_tokens", 0)


def _decode(proto, frames, stream):
    calls, text, usage = [], [], {}
    if not frames:
        raise ConnectionError("missing response")
    for frame in frames:
        event = frame.get("type", "")
        nested = frame.get("response", {})
        if (frame.get("error") or nested.get("error") or event == "error"
                or event.endswith((".failed", ".incomplete", ".cancelled", ".canceled", ".error"))
                or any(obj.get("status") in {"failed", "incomplete", "cancelled", "canceled", "error"}
                       for obj in (frame, nested, frame.get("item", {})))):
            raise ProviderError("provider signalled failure")
    if stream:
        if proto == "responses":
            if (any(f.get("type") == "response.completed" for f in frames[:-1])
                    or any(f.get("type") == "response.created" for f in frames[1:])):
                raise ProviderError("duplicate or premature response boundary")
            seq = [f.get("sequence_number") for f in frames]
            if (frames[0].get("type") != "response.created" or frames[-1].get("type") != "response.completed"
                    or (any(x is not None for x in seq) and (seq[0] not in (0,1)
                        or seq != list(range(seq[0],seq[0]+len(seq)))))):
                raise ConnectionError("missing response frames")
        if proto == "ollama" and (not frames[-1].get("done") or any(f.get("done") for f in frames[:-1])):
            raise ConnectionError("missing Ollama completion")
        if proto == "anthropic":
            if frames[0]["type"] != "message_start" or frames[-1]["type"] != "message_stop":
                raise ConnectionError("missing message frames")
            events = [f["type"] for f in frames]
            if (events.count("message_start") != 1 or events.count("message_stop") != 1
                    or events.count("message_delta") != 1 or events[-2] != "message_delta"):
                raise ProviderError("invalid message boundaries")
            active = None
            for frame in frames:
                if frame["type"] == "content_block_start":
                    if active is not None:
                        raise ProviderError("overlapping content blocks")
                    active = frame["index"]
                elif frame["type"] in {"content_block_stop", "content_block_delta"}:
                    if active is None or frame["index"] != active:
                        raise ProviderError("content outside block")
                    if frame["type"] == "content_block_stop":
                        active = None
            opened = [f["index"] for f in frames if f["type"] == "content_block_start"]
            closed = [f["index"] for f in frames if f["type"] == "content_block_stop"]
            if opened != closed or opened != list(range(len(opened))):
                raise ConnectionError("missing message block")
    if proto in ("chat", "ollama"):
        pending = {}
        finished = False
        for d in frames:
            if "error" in d:
                raise ProviderError("stream rejected")
            if proto == "ollama":
                msg = d.get("message", {})
                if d.get("done"):
                    usage, finished = d, d.get("done_reason", "stop") == "stop"
            else:
                if finished:
                    if d.get("choices") != [] or not d.get("usage") or usage:
                        raise ProviderError("content after terminal choice")
                    usage = d["usage"]
                    continue
                usage = d.get("usage") or usage
                if not d.get("choices"):
                    continue
                choice, = d["choices"]
                msg = choice["delta" if stream else "message"]
                if choice.get("finish_reason"):
                    if choice["finish_reason"] not in {"stop", "tool_calls"}:
                        raise ProviderError("incomplete model output")
                    finished = True
            if msg.get("content"):
                text.append(msg["content"])
            for i,c in enumerate(msg.get("tool_calls") or []):
                f = c["function"]
                if proto == "ollama":
                    calls.append(dict(id="local-"+str(len(calls)), name=f["name"], arguments=_obj(f["arguments"])))
                    continue
                x = pending.setdefault(c.get("index",i), dict(id="",name="",arguments=""))
                x["id"] += c.get("id") or ""
                x["name"] += f.get("name") or ""
                x["arguments"] += f.get("arguments") or ""
        for i in sorted(pending):
            c = pending[i]
            calls.append(dict(c, arguments=_obj(c["arguments"])))
        if not finished:
            raise ProviderError("incomplete model output")
    elif proto == "responses":
        d = frames[-1]
        if stream:
            if d["type"] != "response.completed":
                raise ProviderError("incomplete response stream")
            d = d["response"]
        if d.get("status") != "completed":
            raise ProviderError("incomplete response")
        usage = d["usage"]
        for item in d["output"]:
            if item.get("status", "completed") != "completed":
                raise ProviderError("incomplete output item")
            if item["type"] == "message":
                text.extend(b["text"] for b in item["content"] if b["type"] == "output_text")
            elif item["type"] == "function_call":
                calls.append(dict(id=item["call_id"], name=item["name"], arguments=_obj(item["arguments"])))
    else:
        if stream:
            blocks, fragments, reason = {}, {}, None
            for d in frames:
                event = d["type"]
                if event == "message_start":
                    usage.update(d["message"]["usage"])
                elif event == "content_block_start":
                    blocks[d["index"]] = d["content_block"]
                elif event == "content_block_delta":
                    index, delta = d["index"], d["delta"]
                    if delta["type"] == "text_delta":
                        blocks[index]["text"] += delta["text"]
                    elif delta["type"] == "input_json_delta":
                        fragments[index] = fragments.get(index, "") + delta["partial_json"]
                elif event == "message_delta":
                    usage.update(d["usage"])
                    reason = d["delta"]["stop_reason"]
                elif event == "error":
                    raise ProviderError("stream rejected")
            if frames[-1]["type"] != "message_stop":
                raise ProviderError("incomplete message stream")
            for i, value in fragments.items():
                blocks[i]["input"] = _obj(value)
            content = list(blocks.values())
        else:
            d, = frames
            usage, content, reason = d["usage"], d["content"], d["stop_reason"]
        if reason not in {"tool_use","end_turn","stop_sequence"}:
            raise ProviderError("incomplete message")
        for block in content:
            if block["type"] == "text":
                text.append(block["text"])
            elif block["type"] == "tool_use":
                calls.append(dict(id=block["id"],name=block["name"],arguments=_obj(block["input"])))
    return dict(text="".join(text), calls=calls, tokens=_usage(usage))


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ProviderError("provider deadline exceeded")
    return remaining


def _http(config, url, amd, body, deadline, *, relay=False):
    proto = config["protocol"]
    for i in range(config.get("retries",2)+1):
        cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = cls(url.hostname, url.port, timeout=_remaining(deadline))
        try:
            headers = {"Content-Type":"application/json", **_headers(amd)}
            if proto == "anthropic":
                headers["anthropic-version"] = "2023-06-01"
            conn.request("POST", url.path + PATHS[proto], json.dumps(body, allow_nan=False).encode(), headers)
            res = conn.getresponse()
            if res.status == 429 and i < config.get("retries",2):
                delay = float(res.getheader("Retry-After") or 2**i)
                if not 0 <= delay < _remaining(deadline):
                    raise ProviderError("provider rate limited")
                time.sleep(delay)
                continue
            if res.status != 200:
                raise ProviderError(f"provider HTTP {res.status}")
            raw = bytearray()
            while True:
                if conn.sock:
                    conn.sock.settimeout(_remaining(deadline))
                part = res.read1(65536)
                _remaining(deadline)
                if not part:
                    break
                raw.extend(part)
                if len(raw) > LIMIT:
                    raise ProviderError("provider response too large")
            if res.length not in (None,0):
                raise ConnectionError("incomplete body")
            if body["stream"]:
                frames = []
                done = False
                for line in raw.decode().splitlines():
                    if proto != "ollama":
                        if not line.startswith("data:"):
                            continue
                        line = line[5:].strip()
                    if line == "[DONE]":
                        if done:
                            raise ProviderError("duplicate stream terminator")
                        done = True
                    elif line:
                        if done:
                            raise ConnectionError("trailing frame")
                        frames.append(json.loads(line))
                if proto == "chat" and not done:
                    raise ConnectionError("missing terminal frame")
            else:
                frames = [json.loads(raw)]
            decoded = _decode("responses" if relay else proto, frames, body["stream"])
            return raw if relay else decoded
        finally:
            conn.close()


def complete(config, messages, tools, timeout):
    """Return one whole turn. A malformed or unmetered response is never executable."""
    try:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ProviderError("invalid timeout")
        deadline = time.monotonic()+timeout
        url, amd = endpoint(config)
        guard([config, messages, tools])
        if config["protocol"] == "codex":
            result = _codex(config, url, amd, messages, tools, deadline)
        else:
            result = _http(config, url, amd, _body(config, messages, tools), deadline)
        allowed = {tool["function"]["name"] for tool in tools}
        calls = result["calls"]
        if (type(result["tokens"]) is not int or result["tokens"] <= 0
                or not isinstance(result["text"], str) or not (result["text"] or calls)
                or len({c["id"] for c in calls}) != len(calls)
                or any(not isinstance(c["id"], str) or not c["id"] or c["name"] not in allowed
                       or not isinstance(c["arguments"],dict) for c in calls)):
            raise ProviderError("invalid provider result")
        return guard(result)
    except ProviderError:
        raise
    except (ConnectionError, TimeoutError, http.client.IncompleteRead, socket.gaierror, subprocess.TimeoutExpired):
        raise ConnectionError("transport interrupted") from None
    except Exception:
        raise ProviderError("provider request failed") from None


def _codex(config, url, amd, messages, tools, deadline):
    executable = shutil.which("codex")
    if not executable:
        raise ProviderError("Codex CLI unavailable")
    instruction = ('Reply exactly once using only the JSON object {"text":"...","calls":[]}. '
                   'To request tools, use calls entries {"id":"...","name":"...","arguments":{}}. '
                   'Do not invoke native tools. Follow the supplied conversation.\n')
    prompt = instruction + json.dumps(dict(messages=messages,tools=tools), allow_nan=False)
    with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as server:
        path = str(Path(tmp) / "broker.sock")
        server.bind(path)
        server.listen(1)
        bridge = Path(__file__).resolve().with_name("codex_bridge.py")
        cmd = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
               "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
               "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
               "--tmpfs", "/tmp", "--dev", "/dev", "--proc", "/proc", "--chdir", "/tmp",
               "--ro-bind", executable, "/codex", "--ro-bind", str(bridge), "/bridge.py",
               "--ro-bind", path, "/broker.sock", "--dir", "/tmp/home",
               "--setenv", "HOME", "/tmp/home", "--setenv", "CODEX_HOME", "/tmp/home",
               "--setenv", "PATH", "/usr/bin", "--setenv", "LC_ALL", "C.UTF-8",
               "/usr/bin/python3", "-IB", "/bridge.py", config["model"]]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env={"PATH":"/usr/bin"})
        try:
            proc.stdin.write(prompt.encode())
            proc.stdin.close()
            while proc.poll() is None:
                server.settimeout(min(.1, _remaining(deadline)))
                try:
                    conn, _ = server.accept()
                except TimeoutError:
                    continue
                with conn:
                    conn.settimeout(_remaining(deadline))
                    raw = conn.makefile("rb").read(LIMIT+1)
                    if len(raw) > LIMIT:
                        raise ProviderError("CLI prompt too large")
                    body = guard(json.loads(raw))
                    body.pop("prompt_cache_key", None)
                    body.pop("client_metadata", None)
                    body.update(stream=True, store=False, tools=[], model=config["model"],
                                max_output_tokens=config.get("max_tokens",2048))
                    response = _http(config, url, amd, body, deadline, relay=True)
                    conn.sendall(response)
                break
            proc.stdin = None
            output, _ = proc.communicate(timeout=_remaining(deadline))
            if proc.returncode:
                raise ProviderError("isolated Codex CLI failed")
            record = json.loads(output)
            answer = _obj(record["answer"])
            return dict(text=answer["text"], calls=answer["calls"], tokens=_usage(record["usage"]))
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


def probe(config, timeout=20):
    """Only a synthetic schema and a constant prompt. Never invoke the requested tool."""
    tools = [dict(type="function", function=dict(name="echo", description="Echo a number",
             parameters=dict(type="object", properties={"n":{"type":"integer"}},
                             required=["n"], additionalProperties=False)))]
    result = complete(config, [dict(role="user", content="Call echo with n=7.")], tools, timeout)
    if len(result["calls"]) != 1 or result["calls"][0]["arguments"] != {"n":7}:
        raise ProviderError("tool probe did not match")
    return dict(protocol=config["protocol"], model=config["model"], stream=config.get("stream",False),
                tool="echo", tokens=result["tokens"])


if __name__ == "__main__":
    import argparse
    from .secrets import isolate
    isolate()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--protocol", required=True, choices=PATHS)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    try:
        result = probe(dict(protocol=args.protocol, model=args.model, base_url=args.base_url,
                            stream=args.stream, max_tokens=256))
        print(json.dumps(result))
    except (ProviderError, ConnectionError) as error:
        parser.exit(1, str(error) + "\n")
