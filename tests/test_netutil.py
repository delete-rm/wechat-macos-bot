import socket
import socketserver
import unittest
from unittest import mock

from botlib import netutil


class _Server(netutil.WindowsExclusiveBind, socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ReuseAddressTests(unittest.TestCase):
    def test_platform_flag(self):
        with mock.patch.object(netutil, "IS_WINDOWS", False):
            self.assertTrue(netutil.reuse_address())
        with mock.patch.object(netutil, "IS_WINDOWS", True):
            self.assertFalse(netutil.reuse_address())


class BindTests(unittest.TestCase):
    def test_second_bind_fails(self):
        port = _free_port()
        first = _Server(("127.0.0.1", port), socketserver.BaseRequestHandler)
        try:
            with self.assertRaises(OSError):
                _Server(("127.0.0.1", port), socketserver.BaseRequestHandler)
        finally:
            first.server_close()

    def test_windows_sets_exclusive_option_before_bind(self):
        """Windows 上必须先设 SO_EXCLUSIVEADDRUSE 再走原生 server_bind。"""
        order = []

        class Base:
            def server_bind(self):
                order.append("bind")

        class Probe(netutil.WindowsExclusiveBind, Base):
            def __init__(self):
                self.socket = mock.Mock()
                self.socket.setsockopt.side_effect = lambda *a: order.append("opt")

        with mock.patch.object(netutil, "IS_WINDOWS", True), mock.patch.object(
            socket, "SO_EXCLUSIVEADDRUSE", 1024, create=True
        ):
            probe = Probe()
            probe.server_bind()

        self.assertEqual(order, ["opt", "bind"])
        self.assertEqual(probe.socket.setsockopt.call_args.args[0], socket.SOL_SOCKET)

    def test_posix_does_not_touch_exclusive_option(self):
        class Base:
            def server_bind(self):
                return None

        class Probe(netutil.WindowsExclusiveBind, Base):
            def __init__(self):
                self.socket = mock.Mock()

        with mock.patch.object(netutil, "IS_WINDOWS", False), mock.patch.object(
            socket, "SO_EXCLUSIVEADDRUSE", 1024, create=True
        ):
            probe = Probe()
            probe.server_bind()

        self.assertFalse(probe.socket.setsockopt.called)


class BindErrorTests(unittest.TestCase):
    def test_busy_port_message(self):
        message = netutil.bind_error(36061, OSError(48, "Address already in use"))
        self.assertIn("36061", message)
        self.assertIn("WXBOT_PORT", message)

    def test_wsa_in_use_is_recognised(self):
        error = OSError(10048, "only one usage of each socket address")
        self.assertIn("已被占用", netutil.bind_error(58080, error))

    def test_linux_errno_is_recognised(self):
        # Linux 的 EADDRINUSE 是 98，不在 macOS(48)/Windows(10048) 的编号里。
        # 只比数字会让 CI 上的报错退化成 "监听端口失败"，用户看不到怎么换端口。
        error = OSError(98, "Address already in use")
        message = netutil.bind_error(36060, error)
        self.assertIn("已被占用", message)
        self.assertIn("WXBOT_PORT", message)

    def test_other_error_passes_detail(self):
        message = netutil.bind_error(1, OSError(13, "Permission denied"))
        self.assertIn("Permission denied", message)


if __name__ == "__main__":
    unittest.main()
