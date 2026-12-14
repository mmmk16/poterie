import pytest

from poterie import egress
from poterie.egress import InvalidHost


def test_config_allows_exact_hosts_and_dotted_domains():
    text = egress.squid_config(["pypi.org", ".github.com"])

    assert "acl allowed dstdomain pypi.org .github.com" in text
    assert "http_access allow allowed" in text


def test_config_denies_everything_else_last():
    lines = egress.squid_config(["pypi.org"]).splitlines()

    assert lines[-1] == "http_access deny all"
    assert lines.index("http_access allow allowed") < lines.index("http_access deny all")


def test_config_limits_ports_before_allowing():
    lines = egress.squid_config(["pypi.org"]).splitlines()

    assert "acl Safe_ports port 80 443" in lines
    assert lines.index("http_access deny !Safe_ports") < lines.index("http_access allow allowed")
    assert lines.index("http_access deny CONNECT !SSL_ports") < lines.index("http_access allow allowed")


def test_host_covered_by_a_dotted_domain_is_dropped():
    """Squid は、重なる書き方（example.com と .example.com）を誤りとして扱う。"""
    text = egress.squid_config(["api.github.com", ".github.com", "github.com", "pypi.org", "pypi.org"])

    assert "acl allowed dstdomain .github.com pypi.org" in text


@pytest.mark.parametrize(
    "host", ["", "exa mple.com", "example.com\nhttp_access allow all", "a/b", "*.example.com", ".", "-x.com"]
)
def test_invalid_host_is_refused(host):
    with pytest.raises(InvalidHost):
        egress.squid_config(["pypi.org", host])


def test_empty_list_is_refused():
    with pytest.raises(InvalidHost):
        egress.squid_config([])


LOG = """\
1765350000.123      0 172.19.0.3 TCP_DENIED/403 3861 CONNECT www.python.org:443 - HIER_NONE/- text/html
1765350001.456    210 172.19.0.3 TCP_TUNNEL/200 5120 CONNECT pypi.org:443 - HIER_DIRECT/151.101.0.223 -
1765350002.789      0 172.19.0.3 TCP_DENIED/403 3900 GET http://example.com/index.html - HIER_NONE/- text/html
1765350003.000      0 172.19.0.3 TCP_DENIED/403 3861 CONNECT www.python.org:443 - HIER_NONE/- text/html
squid: some startup message
"""


def test_blocked_hosts_are_extracted_once_each_in_order():
    assert egress.blocked_hosts(LOG) == ["www.python.org", "example.com"]


def test_no_blocked_hosts():
    assert egress.blocked_hosts("") == []


def test_open_config_allows_every_host_on_web_ports_only():
    lines = egress.open_config().splitlines()

    assert lines[-1] == "http_access allow all"
    assert "acl Safe_ports port 80 443" in lines
    assert lines.index("http_access deny !Safe_ports") < lines.index("http_access allow all")


def test_open_config_refuses_the_host_and_the_local_network_first():
    """コンテナから、ホストの中のサービス（推論サーバやコア）に届かせない。"""
    lines = egress.open_config().splitlines()

    inside = next(line for line in lines if line.startswith("acl inside dst "))
    for network in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"):
        assert network in inside.split()
    assert lines.index("http_access deny inside") < lines.index("http_access allow all")
