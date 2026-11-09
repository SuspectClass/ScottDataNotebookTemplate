"""Project kernel entry point: report execution permits loopback connections only.

This guard prevents accidental remote lookups; it is not a security sandbox for
untrusted Python code. Dependencies are installed before report execution.
"""
import ipaddress
import socket
from ipykernel.kernelapp import IPKernelApp

_original_connect = socket.socket.connect
_original_connect_ex = socket.socket.connect_ex
_original_getaddrinfo = socket.getaddrinfo


def local_address(address) -> None:
    if not isinstance(address, tuple):  # Unix-domain sockets
        return
    host = address[0]
    if host == "localhost":
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise OSError("Offline report kernel: external network access is disabled")


def connect(sock, address):
    local_address(address)
    return _original_connect(sock, address)


def connect_ex(sock, address):
    local_address(address)
    return _original_connect_ex(sock, address)


def getaddrinfo(host, *args, **kwargs):
    local_address((host, 0))
    return _original_getaddrinfo(host, *args, **kwargs)


if __name__ == "__main__":
    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo
    IPKernelApp.launch_instance()
