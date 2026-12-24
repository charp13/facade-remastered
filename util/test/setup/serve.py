"""A small file server with bad habits, for the tests of the installer's downloads.

  python serve.py <port> <folder>
GET /<file>                 the file, with Range support
The first part of the name decides what goes wrong: "cut-" closes the connection after 300 kB (the next request goes on), "norange-" ignores
Range and cuts once, "bad-" sends wrong bytes, "bad1-" only the first time, "gone-" answers 404, "stall-" stops sending for good after 100 kB,
"login-" answers with a page of the network as a hotel does, "login1-" only the first time, "deny-" answers 403.
"""
import http.server
import os
import re
import sys
import time

folder = sys.argv[2]
seen = {}


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        name = os.path.basename(self.path)
        n = seen[name] = seen.get(name, 0) + 1
        p = os.path.join(folder, name)
        with open(os.path.join(folder, 'requests.log'), 'a') as f:
            f.write('%s %s\n' % (name, self.headers.get('Range', '-')))
        if name.startswith('gone-') or not os.path.isfile(p):
            self.send_error(404)
            return
        if name.startswith('deny-'):
            self.send_error(403)
            return
        if name.startswith('login-') or name.startswith('login1-') and n == 1:
            page = b'<html>Welcome to the hotel</html>'
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return
        with open(p, 'rb') as f:
            data = f.read()
        if name.startswith('bad-') or name.startswith('bad1-') and n == 1:
            data = bytes(len(data))
        m = re.match(r'bytes=(\d+)-', self.headers.get('Range', ''))
        start = int(m.group(1)) if m and not name.startswith('norange-') else 0
        self.send_response(206 if start else 200)
        if start:
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, len(data) - 1, len(data)))
        body = data[start:]
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if name.startswith('cut-') or name.startswith('norange-') and n == 1:
            body = body[:300000]
        if name.startswith('stall-'):
            self.wfile.write(body[:100000])
            self.wfile.flush()
            time.sleep(600)
        self.wfile.write(body)
        self.wfile.flush()
        self.close_connection = True

    def log_message(self, *a):
        pass


http.server.ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
