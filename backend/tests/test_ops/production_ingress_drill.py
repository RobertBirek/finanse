"""Exercise the live proxy using only disposable containers and synthetic requests."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import tempfile
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[3]
PROJECT = 'finanse-live-ingress-' + uuid.uuid4().hex[:12]
HOLDER = PROJECT + '-ip-holder'


def run(*args: str, check: bool = True, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(args, check=check, capture_output=True, text=True, env=env)
    return result.stdout.strip()


def wait_for(test, seconds: int = 45) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return
        time.sleep(0.5)
    raise RuntimeError('synthetic ingress did not reach expected state')


def main() -> None:
    required = ('TEST_BACKEND_IMAGE', 'TEST_FRONTEND_IMAGE', 'TEST_CADDY_IMAGE')
    if not all(os.environ.get(key) for key in required):
        raise SystemExit('Set TEST_BACKEND_IMAGE, TEST_FRONTEND_IMAGE and TEST_CADDY_IMAGE')
    with tempfile.TemporaryDirectory(prefix='finanse-live-ingress-') as tmp:
        folder = pathlib.Path(tmp)
        (folder / 'echo.py').write_text('''import json,threading\nfrom http.server import BaseHTTPRequestHandler,ThreadingHTTPServer\nclass H(BaseHTTPRequestHandler):\n def do_GET(self):\n  b=json.dumps({"xff":self.headers.get("X-Forwarded-For"),"proto":self.headers.get("X-Forwarded-Proto")}).encode();self.send_response(200);self.end_headers();self.wfile.write(b)\n def log_message(self,*args): pass\nthreading.Thread(target=ThreadingHTTPServer(("0.0.0.0",5173),H).serve_forever,daemon=True).start()\nThreadingHTTPServer(("0.0.0.0",8000),H).serve_forever()\n''')
        (folder / 'Caddyfile').write_text('''{\n    admin off\n}\nfinanse.birek.online {\n    tls internal\n    reverse_proxy frontend:80\n}\n''')
        (folder / 'compose.yaml').write_text('''services:\n  backend:\n    image: ${TEST_BACKEND_IMAGE:?}\n    entrypoint: [python, -u, /mock/echo.py]\n    volumes: ["${DRILL_DIR:?}/echo.py:/mock/echo.py:ro"]\n    networks:\n      inner:\n        aliases: [live-vite]\n  caddy:\n    image: ${TEST_CADDY_IMAGE:?}\n    volumes: ["${DRILL_DIR:?}/Caddyfile:/etc/caddy/Caddyfile:ro"]\n    ports: ['127.0.0.1::443']\n    networks: [edge]\n  frontend:\n    image: ${TEST_FRONTEND_IMAGE:?}\n    volumes:\n      - "${DRILL_REPO:?}/frontend/nginx.conf:/etc/nginx/conf.d/default.conf:ro"\n      - "${DRILL_REPO:?}/frontend/ingress-watch.sh:/opt/live/frontend-watch.sh:ro"\n    command: [/bin/sh, /opt/live/frontend-watch.sh]\n    restart: on-failure\n    depends_on: [backend, caddy]\n    networks: [edge, inner]\nnetworks:\n  edge: {}\n  inner:\n    internal: true\n''')
        env = {**os.environ, 'DRILL_DIR': str(folder), 'DRILL_REPO': str(ROOT)}
        compose = ['docker', 'compose', '-p', PROJECT, '-f', str(folder / 'compose.yaml')]
        docker = lambda *a, **kw: run('docker', *a, **kw)
        dc = lambda *a, **kw: run(*compose, *a, env=env, **kw)
        frontend = PROJECT + '-frontend-1'
        caddy = PROJECT + '-caddy-1'
        backend = PROJECT + '-backend-1'
        try:
            dc('up', '-d')
            def through_caddy() -> dict:
                port = dc('port', 'caddy', '443').rsplit(':', 1)[1]
                output = run('curl', '--noproxy', '*', '-ksS', '--max-time', '3',
                             '--connect-to', f'finanse.birek.online:443:127.0.0.1:{port}',
                             '-H', 'X-Forwarded-For: 203.0.113.75',
                             '-H', 'X-Forwarded-Proto: http',
                             'https://finanse.birek.online/api/health', check=False)
                try:
                    return json.loads(output)
                except ValueError:
                    return {}
            def ingress_ip() -> str:
                return docker('inspect', caddy, '--format',
                              '{{with index .NetworkSettings.Networks "' + PROJECT + '_edge"}}{{.IPAddress}}{{end}}')
            def is_ready() -> bool:
                response = through_caddy()
                return bool(response.get('xff') and response['xff'] not in ('203.0.113.75', ingress_ip())
                            and response.get('proto') == 'https')
            wait_for(is_ready)
            print('PASS: Caddy supplies client IP and HTTPS; external forged headers ignored')
            port = dc('port', 'caddy', '443').rsplit(':', 1)[1]
            status = run('curl', '--noproxy', '*', '-ksS', '--max-time', '3',
                         '--connect-to', f'finanse.birek.online:443:127.0.0.1:{port}',
                         '-H', 'Host: attacker.invalid',
                         'https://finanse.birek.online/api/health', check=False)
            assert not status or 'xff' not in status, f'foreign Host reached the backend: {status}'
            print('PASS: Caddy does not route a foreign Host to the application')
            probe = '''import json,urllib.request,urllib.error\nbase="http://frontend/api/health"\nr=urllib.request.Request(base,headers={"Host":"finanse.birek.online","X-Forwarded-For":"203.0.113.75","X-Forwarded-Proto":"https"})\nwith urllib.request.urlopen(r) as x: d=json.load(x)\nassert d["xff"]!="203.0.113.75" and d["proto"]=="http",d\n'''
            docker('exec', backend, 'python', '-c', probe)
            print('PASS: direct peer cannot spoof forwarding headers')
            dc('stop', '-t', '5', 'frontend')
            exit_code = docker('inspect', frontend, '--format', '{{.State.ExitCode}}')
            assert exit_code == '0', f'frontend did not stop gracefully: exit {exit_code}'
            dc('start', 'frontend')
            wait_for(is_ready)
            print('PASS: frontend handles the nginx image stop signal gracefully')
            restart_count = int(docker('inspect', frontend, '--format', '{{.RestartCount}}'))
            dc('stop', 'caddy')
            wait_for(lambda: int(docker('inspect', frontend, '--format', '{{.RestartCount}}')) > restart_count)
            dc('start', 'caddy')
            wait_for(is_ready)
            print('PASS: frontend fails closed when Caddy DNS is unavailable and recovers')
            old = ingress_ip()
            dc('stop', 'caddy')
            dc('rm', '-f', 'caddy')
            docker('run', '-d', '--name', HOLDER, '--network', PROJECT + '_edge', '--ip', old,
                   '--entrypoint', 'sleep', os.environ['TEST_BACKEND_IMAGE'], '120')
            dc('up', '-d', 'caddy')
            assert ingress_ip() != old, 'synthetic Caddy did not receive a new address'
            def recovered() -> bool:
                state = docker('inspect', frontend, '--format', '{{.State.Status}} {{.RestartCount}}').split()
                return state[0] == 'running' and int(state[1]) >= 1 and is_ready()
            wait_for(recovered)
            print('PASS: frontend repins and recovers after Caddy address changes')
        finally:
            docker('rm', '-f', HOLDER, check=False)
            dc('down', '-v', '--remove-orphans', check=False)


if __name__ == '__main__':
    main()
