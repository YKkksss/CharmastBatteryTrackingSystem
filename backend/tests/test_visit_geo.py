import gzip
from ipaddress import ip_address

import pytest

from app.modules.catalog.visit_collection import country_for, read_country_prefixes


def test_dbip_country_ranges(tmp_path):
    source = tmp_path / "dbip-country-lite.csv.gz"
    source.write_bytes(gzip.compress(
        b"1.0.1.0,1.0.3.255,CN\n"
        b"1.0.4.0,1.0.4.255,AU\n"
        b"8.8.8.8,8.8.8.8,US\n"
        b"9.9.9.0,9.9.9.255,ZZ\n"
        b"10.0.0.0,10.255.255.255,CN\n"
        b"224.0.0.0,255.255.255.255,CN\n"
        b"2001:4860::,2001:4860:ffff:ffff:ffff:ffff:ffff:ffff,US\n"
        b"2400:3200::,2400:3200::ffff,CN\n"
    ))
    countries = read_country_prefixes(source)
    for address, expected in (
        ("1.0.0.255", "unknown"), ("1.0.1.0", "CN"), ("1.0.3.255", "CN"), ("1.0.4.0", "AU"),
        ("1.0.5.0", "unknown"), ("8.8.8.8", "US"), ("8.8.8.9", "unknown"), ("9.9.9.9", "unknown"),
        ("10.1.2.3", "unknown"), ("224.0.0.1", "unknown"), ("250.1.1.1", "unknown"),
        ("2001:4860:4860::8888", "US"), ("2400:3200::ffff", "CN"), ("2400:3200::1:0", "unknown"),
    ):
        assert country_for(ip_address(address), countries) == expected


@pytest.mark.parametrize("content", [
    b"", b"8.8.8.9,8.8.8.8,US", b"8.8.8.8,8.8.8.8,usa", b"8.8.8.8,::1,US",
    b"8.8.8.8,8.8.8.9,US\n8.8.8.9,8.8.8.10,CA", b"broken",
])
def test_invalid_dbip_ranges(tmp_path, content):
    source = tmp_path / "invalid.csv.gz"
    source.write_bytes(gzip.compress(content))
    with pytest.raises(OSError):
        read_country_prefixes(source)


def test_truncated_dbip_file(tmp_path):
    source = tmp_path / "truncated.csv.gz"
    source.write_bytes(gzip.compress(b"1.0.1.0,1.0.3.255,CN\n")[:-4])
    with pytest.raises(OSError):
        read_country_prefixes(source)


if __name__ == "__main__":
    from pathlib import Path
    from sys import getsizeof
    from time import perf_counter
    from timeit import timeit

    path = Path("../.cache/dbip-202612.csv.gz")
    for _ in range(3):
        start = perf_counter()
        data = read_country_prefixes(path)
        print("seconds", perf_counter() - start)
    print("rows", len(data[4]) // 10, len(data[6]) // 34, "bytes", sum(map(getsizeof, data.values())))
    for sample in ("1.0.1.0", "1.0.3.255", "8.8.8.8", "10.0.0.1", "2001:4860:4860::8888", "2400:3200::1", "2606:4700:4700::1111"):
        addr = ip_address(sample)
        print(sample, country_for(addr, data), "query us", timeit(lambda: country_for(addr, data), number=50000) * 20)
