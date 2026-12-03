#!/usr/bin/env python3
"""Servidor estático local para ver o catálogo (e a build, se houver).

  python3 tools/serve.py [--dir preview] [--port 8080]

O cliente exige HTTP (não abre via file:), então este é o jeito de testar uma
build local: copie o dist para <dir>/<versao>/ e abra /<versao>/index.html.
"""
import argparse, functools, http.server, socketserver, sys


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", default="preview")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                directory=args.dir)
    with socketserver.TCPServer(("0.0.0.0", args.port), handler) as httpd:
        print("servindo %s em http://localhost:%d/ (Ctrl+C para parar)"
              % (args.dir, args.port))
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
