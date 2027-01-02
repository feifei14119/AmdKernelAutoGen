import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import shutil
from threading import Thread

import pytest

from harness import providers as p


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(p, "get", lambda *args: pytest.fail("local request accessed a credential"))
    replies = []
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, dict(self.headers),json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, response = replies.pop(0)
            self.send_response(status)
            self.send_header("Retry-After","0")
            self.send_header("Location", "http://localhost:1/private")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1",0), Handler) as httpd:
        worker = Thread(target=httpd.serve_forever, args=(.01,), daemon=True)
        worker.start()
        try:
            yield dict(base_url=f"http://127.0.0.1:{httpd.server_port}",model="demo"), replies, seen
        finally:
            httpd.shutdown()
            worker.join()


def sse(events):
    return "".join("data: " + json.dumps(event) + "\n\n" for event in events).encode()


def responses(text):
    item = dict(type="message", id="msg_1", role="assistant", status="completed",
                content=[dict(type="output_text", text=text, annotations=[])])
    response = dict(id="resp_1", object="response", status="completed", output=[item],
                    usage=dict(input_tokens=10,output_tokens=7,total_tokens=17))
    events = [dict(type="response.created",response=dict(response,status="in_progress",output=[])),
              dict(type="response.output_item.added",output_index=0,item=dict(item,status="in_progress",content=[])),
              dict(type="response.output_text.delta",item_id="msg_1",output_index=0,content_index=0,delta=text),
              dict(type="response.output_item.done",output_index=0,item=item),
              dict(type="response.completed",response=response)]
    return [dict(e,sequence_number=i) for i,e in enumerate(events)]


@pytest.mark.parametrize("protocol", ["chat", "responses", "anthropic", "ollama"])
@pytest.mark.parametrize("stream", [True,False])
def test_tool_wire_contract(server, protocol, stream):
    cfg, replies, seen = server
    cfg.update(protocol=protocol,stream=stream)
    function = dict(name="echo",arguments='{"n":7}')
    if protocol == "chat":
        msg = dict(content=None, tool_calls=[dict(index=0,id="id",function=function)])
        d = dict(choices=[dict(message=msg,finish_reason="tool_calls")],usage=dict(total_tokens=8))
        frames = [dict(choices=[dict(delta=dict(tool_calls=[dict(index=0,id="id",
                         function=dict(name="echo",arguments='{"n":'))]),finish_reason=None)]),
                  dict(choices=[dict(delta=dict(tool_calls=[dict(index=0,function=dict(arguments="7}"))]),
                                     finish_reason="tool_calls")]), dict(choices=[],usage=d["usage"])]
        wire = sse(frames)+b"data: [DONE]\n\n"
    elif protocol == "responses":
        d = dict(status="completed",output=[dict(type="function_call",call_id="id",**function)],
                 usage=dict(total_tokens=8))
        wire = sse([dict(type="response.created"),dict(type="response.completed",response=d)])
    elif protocol == "anthropic":
        block = dict(type="tool_use",id="id",name="echo",input={"n":7})
        d = dict(content=[block],usage=dict(input_tokens=5,output_tokens=3),stop_reason="tool_use")
        wire = sse([dict(type="message_start",message=dict(usage=dict(input_tokens=5))),
                    dict(type="content_block_start",index=0,content_block=dict(block,input={})),
                    dict(type="content_block_delta",index=0,delta=dict(type="input_json_delta",partial_json='{"n":7}')),
                    dict(type="content_block_stop",index=0),
                    dict(type="message_delta",usage=dict(output_tokens=3),delta=dict(stop_reason="tool_use")),
                    dict(type="message_stop")])
    else:
        d = dict(message=dict(tool_calls=[dict(function=dict(name="echo",arguments={"n":7}))]),
                 done=True,prompt_eval_count=5,eval_count=3)
        wire = json.dumps(d).encode()+b"\n"
    replies.append((200,wire if stream else json.dumps(d).encode()))
    assert p.probe(cfg)["tokens"] == 8
    path, headers, body = seen[0]
    assert path == p.PATHS[protocol] and body["stream"] == stream
    assert not {"Authorization","user","Ocp-Apim-Subscription-Key"}.intersection(headers)


def test_rate_limit_and_no_redirect(server):
    cfg, replies, seen = server
    cfg.update(protocol="responses")
    replies.extend([(429,b"secret"),(200,json.dumps(responses("OK")[-1]["response"]).encode())])
    assert p.complete(cfg, [], [], 2) == dict(text="OK",calls=[],tokens=17)
    replies.append((302,b"NEVER_PRINT_THIS"))
    with pytest.raises(p.ProviderError) as raised:
        p.complete(cfg, [], [], 2)
    assert str(raised.value) == "provider HTTP 302" and len(seen) == 3


@pytest.mark.parametrize("url", ["http://llm-api.amd.com/v1","https://llm-api.amd.com.attacker.org",
                                 "http://x@localhost:8000","http://localhost/v1?key=abc",
                                 "https://llm-api.amd.com:8888/v1","http://10.0.0.5"])
def test_endpoint_filter(url):
    with pytest.raises(p.ProviderError):
        p.complete(dict(protocol="chat",model="test",base_url=url),[],[],2)


def test_stream_gap_or_missing_terminal(server):
    cfg, replies, _ = server
    cfg.update(protocol="responses",stream=True)
    events = responses("OK")
    for frames in (events[:-1], events[:2]+events[3:]):
        replies.append((200,sse(frames)))
        with pytest.raises(ConnectionError,match="transport interrupted"):
            p.complete(cfg,[],[],1)
    cfg.update(protocol="chat")
    replies.append((200,sse([dict(choices=[dict(delta=dict(content="OK"),finish_reason="stop")],
                                   usage=dict(total_tokens=2))])))
    with pytest.raises(ConnectionError):
        p.complete(cfg,[],[],1)


def test_followup_payloads():
    messages = [dict(role="assistant",content=None,tool_calls=[dict(id="x",type="function",
                function=dict(name="read",arguments='{"path":"a"}'))]),
                dict(role="tool",tool_call_id="x",content="ok")]
    def body(proto):
        return p._body(dict(protocol=proto,model="test"),messages,[])
    assert body("ollama")["messages"][1]["tool_name"] == "read"
    assert body("responses")["input"][1]["call_id"] == "x"
    assert body("anthropic")["messages"][1]["content"][0]["tool_use_id"] == "x"


@pytest.mark.skipif(not shutil.which("codex"), reason="Codex CLI unavailable")
def test_real_isolated_codex_local_only(server):
    config, replies, seen = server
    config.update(protocol="codex")
    replies.append((200,sse(responses(json.dumps(dict(text="OK",calls=[]))))))
    assert p.complete(config, [dict(role="user",content="OK")], [], 15) == dict(text="OK",calls=[],tokens=17)
    assert len(seen)==1 and seen[0][2]["tools"] == []


@pytest.mark.parametrize("violation", ["late_tool","duplicate","failure","filtered"])
def test_chat_after_finish_rejected(server, violation):
    cfg,replies,_ = server
    cfg.update(protocol="chat",stream=True)
    call = dict(tool_calls=[dict(index=0,id="a",function=dict(name="echo",arguments='{"n":7}'))])
    finished = dict(choices=[dict(delta=dict(content="OK"),finish_reason="stop")])
    frames = [finished, dict(choices=[dict(delta=call,finish_reason="tool_calls")])]
    if violation == "duplicate":
        frames = [finished,finished]
    elif violation == "failure":
        frames = [dict(error={"message":"private"}),finished]
    elif violation == "filtered":
        frames = [dict(choices=[dict(delta={},finish_reason="content_filter")]),finished]
    frames.append(dict(choices=[],usage=dict(total_tokens=8)))
    replies.append((200,sse(frames)+b"data: [DONE]\n\n"))
    with pytest.raises(p.ProviderError):
        p.probe(cfg)


@pytest.mark.parametrize("kind", ["response.failed","response.incomplete","response.completed",
                                  "response.cancelled","error","response.created"])
def test_responses_never_recover_within_failed_stream(server, kind):
    cfg,replies,_ = server
    cfg.update(protocol="responses",stream=True)
    d = dict(status="completed",output=[dict(type="function_call",call_id="x",name="echo",
                                             arguments='{"n":7}')],usage=dict(total_tokens=8))
    replies.append((200,sse([dict(type="response.created"),dict(type=kind),
                            dict(type="response.completed",response=d)])))
    with pytest.raises(p.ProviderError):
        p.probe(cfg)
