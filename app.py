import json, os, select, socket, subprocess, threading, uuid
from urllib.parse import quote

PORT = int(os.environ.get('PORT', '8080'))
UUID = os.environ.get('VLESS_UUID') or str(uuid.uuid4())
WS_PATH = os.environ.get('WS_PATH', '/vless')
DOMAIN = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'quantumpanel-production.up.railway.app')
XRAY_PORT = 10000

config = {
    'log': {'loglevel': 'warning'},
    'inbounds': [{
        'listen': '127.0.0.1', 'port': XRAY_PORT, 'protocol': 'vless',
        'settings': {'clients': [{'id': UUID}], 'decryption': 'none'},
        'streamSettings': {'network': 'ws', 'wsSettings': {'path': WS_PATH}},
    }],
    'outbounds': [{'protocol': 'freedom', 'tag': 'direct'}],
}
with open('/tmp/xray.json', 'w') as f:
    json.dump(config, f)
xray = subprocess.Popen(['xray', 'run', '-c', '/tmp/xray.json'])

link = (f"vless://{UUID}@{DOMAIN}:443?encryption=none&security=tls&type=ws"
        f"&host={DOMAIN}&path={quote(WS_PATH, safe='')}#QuantumPanel")
print('=' * 60, flush=True)
print('QuantumPanel is running', flush=True)
print('VLESS config:', flush=True)
print(link, flush=True)
print('=' * 60, flush=True)

PANEL = b"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content='width=device-width,initial-scale=1'>
<title>QuantumPanel</title><style>body{font-family:system-ui;background:#0b1020;color:#e8ecff;
display:grid;place-items:center;min-height:100vh;margin:0}.card{background:#151b33;padding:32px;
border-radius:16px;max-width:420px;width:90%}h1{margin:0 0 8px}.ok{color:#4ade80}</style></head>
<body><div class=card><h1>QuantumPanel</h1><p class=ok>&#9679; Online</p>
<p>Custom panel service. VLESS over WebSocket is active.</p>
<p>Your VLESS config link is printed in the Railway deployment logs.</p></div></body></html>"""

def relay(a, b):
    socks = [a, b]
    try:
        while True:
            r, _, _ = select.select(socks, [], [], 120)
            if not r:
                break
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except OSError:
        pass
    finally:
        for s in socks:
            try: s.close()
            except OSError: pass

def handle(client):
    try:
        client.settimeout(30)
        buf = b''
        while b'\r\n\r\n' not in buf and len(buf) < 65536:
            chunk = client.recv(4096)
            if not chunk:
                client.close(); return
            buf += chunk
        head, _, rest = buf.partition(b'\r\n\r\n')
        lines = head.decode('iso-8859-1').split('\r\n')
        path = lines[0].split(' ')[1] if len(lines[0].split(' ')) > 1 else '/'
        headers = {l.split(':', 1)[0].strip().lower(): l.split(':', 1)[1].strip()
                   for l in lines[1:] if ':' in l}
        if headers.get('upgrade', '').lower() == 'websocket' and path.split('?')[0] == WS_PATH:
            upstream = socket.create_connection(('127.0.0.1', XRAY_PORT), timeout=10)
            upstream.sendall(buf)
            client.settimeout(None); upstream.settimeout(None)
            relay(client, upstream)
            return
        if path.startswith('/healthz'):
            body, ctype = b'ok', 'text/plain'
        else:
            body, ctype = PANEL, 'text/html; charset=utf-8'
        resp = (f'HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\n'
                f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode() + body
        client.sendall(resp)
    except OSError:
        pass
    finally:
        try: client.close()
        except OSError: pass

server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(('0.0.0.0', PORT))
server.listen(128)
print(f'Panel listening on 0.0.0.0:{PORT}, VLESS WS path {WS_PATH}', flush=True)
while True:
    conn, _ = server.accept()
    threading.Thread(target=handle, args=(conn,), daemon=True).start()
