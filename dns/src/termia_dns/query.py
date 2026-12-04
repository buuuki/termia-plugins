# SPDX-License-Identifier: GPL-3.0-or-later
import ipaddress
import re

RECORD_TYPES = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SOA")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_QUERY_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?", re.ASCII)


def address(text):
    try:
        candidate = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    return candidate if getattr(candidate, "scope_id", None) is None else None


def dns_name(text, error_key="invalid_target", *, allow_underscores=False):
    try:
        name = text.strip().removesuffix(".").encode("idna").decode("ascii").lower()
    except UnicodeError as error:
        raise ValueError(error_key) from error
    label_pattern = _QUERY_LABEL if allow_underscores else _HOST_LABEL
    if len(name) > 253 or not all(label_pattern.fullmatch(label) for label in name.split(".")):
        raise ValueError(error_key)
    return name


def query_arguments(text, record_type, resolver="", *, dnssec=True):
    options = [
        "-r", "+timeout=3", "+tries=1", "+noall", "+comments", "+answer",
        "+stats", "+ttlid", "+nocmd",
    ]
    options.extend(("+dnssec", "+adflag") if dnssec else ("+nodnssec", "+noadflag"))
    if resolver.strip():
        resolver_address = address(resolver)
        server = str(resolver_address) if resolver_address is not None else dns_name(
            resolver, "invalid_resolver",
        ) + "."
        options.append("@" + server)
    ip = address(text)
    if ip is not None:
        return options + ["-x", str(ip)]
    if record_type not in RECORD_TYPES:
        raise ValueError("invalid_target")
    return options + ["-q", dns_name(text, allow_underscores=True) + ".", "-t", record_type]


def whois_arguments(text):
    ip = address(text)
    return ["--", str(ip) if ip is not None else dns_name(text)]


def authenticated_data(output):
    flags = re.search(r"^;; flags:([^;]*);", output, re.MULTILINE)
    return flags is not None and "ad" in flags[1].split()


def result_status(output, error, succeeded):
    header = re.search(r"^;; ->>HEADER<<-.*status: ([A-Z]+),", output, re.MULTILINE)
    if header and succeeded:
        status = header[1]
        if status == "NXDOMAIN":
            return "not_found"
        if status != "NOERROR":
            return "failed"
        count = re.search(r"^;; flags:.*\bANSWER:\s+(\d+)", output, re.MULTILINE)
        if count:
            return "answer" if int(count[1]) else "empty"
    if "timed out" in (output + error).lower():
        return "timeout"
    return "failed"
