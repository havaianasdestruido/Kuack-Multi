"""Guarda global: nenhum teste pode sair para a internet.

Motivo (dois bugs reais nesta sessão):

* `test_discover_survives_network_failure` apontava só o manifesto para uma
  porta morta; o espelho real respondia — passava offline, falhava no CI.
* `test_base_json_frame_uses_pinned_frame_from_frames_json` clonava o
  Kuack-1.8 de verdade só para falhar num SHA falso — passava com rede,
  falhava no CI.

Os dois "passavam na minha máquina" pelo motivo errado. Agora qualquer
conexão fora de loopback levanta `NetworkBlocked`: se um teste precisar de
rede, tem que injetar `file://`/local ou dar mock explícito. Chamado no
topo de cada módulo de teste (o `discover` importa os módulos como
top-level, então o `setUpModule` do pacote não roda).
"""

import socket
from unittest import mock

ALLOWED_HOSTS = {"127.0.0.1", "::1", "localhost"}
_installed = False
_real_connect = socket.socket.connect


class NetworkBlocked(RuntimeError):
    pass


def _refuse(host):
    raise NetworkBlocked(
        "teste tentou acessar a rede (%r); use mock ou uma URL file:// local"
        % (host,)
    )


def _blocked(*_args, **_kwargs):
    _refuse("?")


def _guarded_connect(self, address, *args, **kwargs):
    host = address[0] if isinstance(address, tuple) else address
    if host not in ALLOWED_HOSTS:
        _refuse(host)
    return _real_connect(self, address, *args, **kwargs)


def install():
    """Liga a guarda uma única vez por processo."""
    global _installed
    if _installed:
        return
    _installed = True
    mock.patch.object(socket.socket, "connect", _guarded_connect).start()
    mock.patch.object(socket, "create_connection", _blocked).start()
    mock.patch.object(socket, "getaddrinfo", _blocked).start()


def assert_all_test_modules_installed(tests_dir):
    """Falha se algum módulo `test_*.py` não chamou `install()`.

    A guarda é opt-in por módulo (o `discover` importa os arquivos como
    top-level, não como `tests.test_x`), então um teste novo que esqueça o
    import volta a depender de rede sem ninguém notar.
    """
    import glob
    import os
    missing = []
    for path in sorted(glob.glob(os.path.join(tests_dir, "test_*.py"))):
        with open(path, encoding="utf-8") as fh:
            if "netguard" not in fh.read():
                missing.append(os.path.basename(path))
    return missing
