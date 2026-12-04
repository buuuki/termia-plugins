# SPDX-License-Identifier: GPL-3.0-or-later
import runpy
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "dns/src/termia_dns/query.py"
module = runpy.run_path(str(SOURCE))
query_arguments = module["query_arguments"]
result_status = module["result_status"]
authenticated_data = module["authenticated_data"]
whois_arguments = module["whois_arguments"]


class DnsQueryTests(unittest.TestCase):
    def test_builds_hostname_query_and_normalizes_idna(self):
        self.assertEqual(query_arguments(" EXÄMPLE.invalid. ", "MX")[-4:],
                         ["-q", "xn--exmple-cua.invalid.", "-t", "MX"])

    def test_builds_txt_queries_for_names_with_underscores(self):
        for target in ("_dmarc.example.invalid", "selector._domainkey.example.invalid"):
            with self.subTest(target=target):
                self.assertEqual(query_arguments(target, "TXT")[-4:],
                                 ["-q", target + ".", "-t", "TXT"])

    def test_builds_reverse_queries_for_both_ip_families(self):
        for target in ("192.0.2.1", "2001:db8::1"):
            with self.subTest(target=target):
                self.assertEqual(query_arguments(target, "A")[-2:], ["-x", target])

    def test_rejects_empty_targets_options_and_extra_arguments(self):
        for target in ("", "@resolver.invalid", "+trace", "-help", "valid.invalid A", "a..b"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                query_arguments(target, "A")
        with self.assertRaises(ValueError):
            query_arguments("valid.invalid", "ANY")

    def test_resolver_selection_ttl_and_dnssec(self):
        default = query_arguments("sample.invalid", "A")
        self.assertFalse(any(arg.startswith("@") for arg in default))
        self.assertIn("+ttlid", default)
        self.assertIn("+dnssec", default)
        self.assertIn("+stats", default)
        custom = query_arguments("sample.invalid", "A", "2001:db8::53", dnssec=False)
        self.assertIn("@2001:db8::53", custom)
        self.assertIn("+nodnssec", custom)
        self.assertIn("@resolver.invalid.", query_arguments("192.0.2.1", "PTR", "Resolver.invalid"))
        for resolver in ("@resolver.invalid", "+trace", "192.0.2.53 -p 5353", "_dns.example.invalid"):
            with self.subTest(resolver=resolver), self.assertRaisesRegex(ValueError, "invalid_resolver"):
                query_arguments("sample.invalid", "A", resolver)

    def test_whois_arguments(self):
        self.assertEqual(whois_arguments(" EXÄMPLE.invalid. "), ["--", "xn--exmple-cua.invalid"])
        self.assertEqual(whois_arguments("2001:db8::1"), ["--", "2001:db8::1"])
        with self.assertRaises(ValueError):
            whois_arguments("-h another.invalid")
        with self.assertRaisesRegex(ValueError, "invalid_target"):
            whois_arguments("_dmarc.example.invalid")

    def test_reads_authenticated_data_from_dns_header_only(self):
        self.assertTrue(authenticated_data(";; flags: qr rd ra ad; QUERY: 1, ANSWER: 1"))
        self.assertFalse(authenticated_data(";; flags: qr rd ra; QUERY: 1, ANSWER: 1"))
        self.assertFalse(authenticated_data("sample.invalid. 60 IN TXT ad"))

    def test_distinguishes_response_statuses(self):
        for status, count, expected in (
            ("NOERROR", 1, "answer"), ("NOERROR", 0, "empty"),
            ("NXDOMAIN", 0, "not_found"), ("SERVFAIL", 0, "failed"),
        ):
            with self.subTest(status=status, count=count):
                response = (f";; ->>HEADER<<- opcode: QUERY, status: {status}, id: 12\n"
                            f";; flags: qr rd ra; QUERY: 1, ANSWER: {count}, AUTHORITY: 0\n")
                self.assertEqual(result_status(response, "", True), expected)
        self.assertEqual(result_status("", "communications error: timed out", False), "timeout")
        self.assertEqual(result_status("", "no servers could be reached", False), "failed")
        self.assertEqual(result_status("unexpected output", "", True), "failed")
