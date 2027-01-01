import threading
lock = threading.Lock()
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import json
from pathlib import Path
from backend import create, MODELS

class Handler(BaseHTTPRequestHandler):
    def reply(self, data, mime='application/json', status=200):
        body = data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path=='/':
            self.reply(Path('index.html').read_bytes(),'text/html; charset=utf-8')
        else:
            self.send_error(404)

    def do_POST(self):
        with lock:
            self.handle_request()

    def handle_request(self):
        if self.headers.get('Content-Type')!='application/json' or self.headers.get('Host') not in ('127.0.0.1:18765','localhost:18765'):
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length',0))
            if not 0<size<=16384:
                raise ValueError('请求长度超出范围')
            data = json.loads(self.rfile.read(size))
            name = data['model']
            backend = data.get('backend','gpu')
            key = (name, backend)
            if name not in MODELS or backend not in ('cpu','gpu'):
                raise ValueError('未知模型')
            if self.path=='/load':
                if self.server.active!=key:
                    self.server.active = None
                    if self.server.model is not None:
                        self.server.model.close()
                    self.server.model = create(backend)
                    self.server.model.load(name)
                    self.server.active = key
                result = dict(model=self.server.model.name)
            elif self.path=='/generate' and self.server.active==key:
                result = self.server.model.generate(data['text'],int(data['limit']))
            else:
                raise ValueError('请重新加载模型')
        except Exception as exc:
            return self.reply(dict(error=str(exc)),status=400)
        result['backend'] = backend
        self.reply(result)

if __name__=='__main__':
    with ThreadingHTTPServer(('127.0.0.1',18765),Handler) as server:
        server.model = None
        server.active = None
        server.serve_forever()
