"""外向きの許可リスト。出口の中継（Squid）の設定文を作り、拒否の記録を読む。"""

import re
from collections.abc import Sequence
from urllib.parse import urlsplit

PROXY_PORT = 3128
CONFIG_PATH_IN_CONTAINER = "/etc/squid/squid.conf"

# ホスト自身と、LAN の中の番地。Docker Desktop の host.docker.internal も、この中に解決される。
INSIDE_NETWORKS = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
    "::1",
    "fc00::/7",
    "fe80::/10",
)

# 英数字とハイフンのラベルを「.」で繋いだもの。先頭の「.」はサブドメイン込みの印。
# 設定文にそのまま埋め込むので、空白や改行を含むものは通さない。
_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?"
_HOST = re.compile(rf"\.?{_LABEL}(\.{_LABEL})*")
_DENIED = re.compile(r"TCP_DENIED\S*\s+\d+\s+(\S+)\s+(\S+)")


class InvalidHost(ValueError):
    """許可リストに、ホスト名として使えないものがある。"""


def validate_host(host: object) -> None:
    """許可リストに書ける形でなければ InvalidHost。"""
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        raise InvalidHost(f"allowed_hosts に、ホスト名として使えないものがある：{host!r}")


def squid_config(hosts: Sequence[str]) -> str:
    """許可した宛先の 80 番と 443 番だけを通し、ほかはすべて拒む設定文を作る。"""
    if not hosts:
        raise InvalidHost("許可リストが空。")
    for host in hosts:
        validate_host(host)
    return "\n".join(
        [
            f"http_port {PROXY_PORT}",
            f"acl allowed dstdomain {' '.join(_without_overlaps(hosts))}",
            "acl SSL_ports port 443",
            "acl Safe_ports port 80 443",
            "acl CONNECT method CONNECT",
            "http_access deny !Safe_ports",
            "http_access deny CONNECT !SSL_ports",
            "http_access allow allowed",
            "http_access deny all",
        ]
    )


def open_config() -> str:
    """どの宛先も 80 番と 443 番で通す設定文を作る。ホストと LAN の中だけは拒む。

    コンテナから、ホストの中のサービス（推論サーバ、コア、検索サーバ）に届かせないため。
    """
    return "\n".join(
        [
            f"http_port {PROXY_PORT}",
            f"acl inside dst {' '.join(INSIDE_NETWORKS)}",
            "acl SSL_ports port 443",
            "acl Safe_ports port 80 443",
            "acl CONNECT method CONNECT",
            "http_access deny !Safe_ports",
            "http_access deny CONNECT !SSL_ports",
            "http_access deny inside",
            "http_access allow all",
        ]
    )


def _without_overlaps(hosts: Sequence[str]) -> list[str]:
    """重複と、サブドメイン込みの指定に含まれるものを除く。Squid は重なりを誤りとして扱う。"""
    domains = [host for host in hosts if host.startswith(".")]
    kept = []
    for host in hosts:
        covered = any(
            host != domain and (host == domain[1:] or host.endswith(domain)) for domain in domains
        )
        if not covered and host not in kept:
            kept.append(host)
    return kept


def blocked_hosts(log: str) -> list[str]:
    """Squid の記録から、拒まれた宛先を重複なく、現れた順に取り出す。"""
    hosts = []
    for method, target in _DENIED.findall(log):
        host = target.rsplit(":", 1)[0] if method == "CONNECT" else urlsplit(target).hostname
        if host and host not in hosts:
            hosts.append(host)
    return hosts
