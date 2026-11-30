from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from main import ratelimit
from main.net import client_ip


class ClientIpTests(SimpleTestCase):
    def ip(self, forwarded=None, remote='10.0.0.1'):
        meta = {'REMOTE_ADDR': remote}
        if forwarded is not None:
            meta['HTTP_X_FORWARDED_FOR'] = forwarded
        return client_ip(RequestFactory().get('/', **meta))

    def test_uses_the_entry_added_by_the_trusted_proxy(self):
        self.assertEqual(self.ip('6.6.6.6, 1.2.3.4'), '1.2.3.4')

    def test_falls_back_to_remote_addr(self):
        self.assertEqual(self.ip(), '10.0.0.1')
        self.assertEqual(self.ip(''), '10.0.0.1')

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_two_trusted_proxies(self):
        self.assertEqual(self.ip('6.6.6.6, 1.2.3.4, 172.16.0.1'), '1.2.3.4')
        self.assertEqual(self.ip('1.2.3.4'), '10.0.0.1')  # fewer entries than proxies

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_no_proxy_ignores_the_header(self):
        self.assertEqual(self.ip('6.6.6.6'), '10.0.0.1')


class RateLimitTests(TestCase):
    def test_allows_up_to_the_limit(self):
        results = [ratelimit.allow('test', 'someone@example.com', 3, 3600) for _ in range(4)]
        self.assertEqual(results, [True, True, True, False])

    def test_identifiers_are_counted_separately_and_case_insensitively(self):
        for _ in range(3):
            ratelimit.allow('test', 'A@example.com', 3, 3600)
        self.assertFalse(ratelimit.allow('test', 'a@example.com', 3, 3600))
        self.assertTrue(ratelimit.allow('test', 'b@example.com', 3, 3600))

    def test_keys_do_not_contain_the_identifier(self):
        self.assertNotIn('someone', ratelimit._key('test', 'someone@example.com', 3600))
