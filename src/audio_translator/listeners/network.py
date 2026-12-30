"""Network address of the machine for the Listener page (AK-7, EC-9)."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass

import ifaddr


@dataclass(frozen=True)
class Candidate:
    address: str
    interface: str


def is_loopback(host: str) -> bool:
    if host.lower() in {"localhost", "localhost.localdomain"} or host.lower().endswith(
        ".localhost"
    ):
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def candidates() -> list[Candidate]:
    """IPv4 addresses of all network interfaces, without loopback and link-local ones."""
    found: list[Candidate] = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if not isinstance(ip.ip, str):
                continue  # IPv6
            addr = ipaddress.ip_address(ip.ip)
            if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
                continue
            found.append(Candidate(ip.ip, adapter.nice_name))
    return found


def route_address() -> str | None:
    """The address the machine would use to reach other networks (sends nothing)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))  # TEST-NET-1: needs a route, no packet is sent
            address: str = sock.getsockname()[0]
        except OSError:
            return None
    return None if address.startswith("0.") else address


def choose(found: list[Candidate], preferred: str | None) -> Candidate | None:
    """The interface of the default route, else the first private address, else the first."""
    if not found:
        return None
    for c in found:
        if c.address == preferred:
            return c
    for c in found:
        if ipaddress.ip_address(c.address).is_private:
            return c
    return found[0]
