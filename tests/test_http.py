import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from curl_cffi import CurlOpt
from config.global_config import GlobalConfig
from config.setting import Setting
from qt_owner import QtOwner
from server import req
from server import server as server_module
from server import user_handler
from server.server import Server, Task
from server.user_handler import DownloadBookHandler, SpeedTestHandler
from tools.status import Status


class _FakeSessionPool:
    def __init__(self, session=None):
        self.session = session or SimpleNamespace()
        self.retire_calls = []
        self.release_calls = []

    async def Acquire(self, request):
        return SimpleNamespace(session=self.session, key=("fake",))

    async def Release(self, entry):
        self.release_calls.append(entry)

    async def RetireEntry(self, entry, reason=""):
        self.retire_calls.append((entry, reason))


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.server = object.__new__(Server)
        self.handler = Mock()
        self.server.handler = {"SimpleNamespace": self.handler}
        self.pool = _FakeSessionPool()
        self.request = SimpleNamespace(
            timeout=10,
            resetCnt=1,
            method="get",
            url="https://example.invalid/",
            params={},
            headers={},
            cookies={},
            proxy={},
            curl_opt={},
            json=None,
            isApi=False,
            isImg=False,
            isParseRes=False,
            ResetToSwitchNextUrl=Mock(),
            GetPri=lambda: "测试请求",
        )
        self.task = Task(self.request, backParam=1)
        self.owner = patch.object(
            server_module,
            "QtOwner",
            return_value=SimpleNamespace(isOfflineModel=False),
        )
        self.owner.start()
        self.addCleanup(self.owner.stop)
        self.log = patch.object(server_module, "Log")
        self.log.start()
        self.addCleanup(self.log.stop)

    def test_retry_success_replaces_error_and_returns_response(self):
        response = SimpleNamespace(raw=SimpleNamespace(infos={}, content=b"", status_code=200))
        call_count = 0

        async def attempt(task, *args):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise server_module.ClassifyRequestError.__globals__["exceptions"].Timeout("测试超时")
            task.res = response

        self.server.Get = attempt
        result = asyncio.run(self.server._Send(self.task, 0, self.pool))
        self.assertIs(result, response)
        self.assertEqual(self.task.status, Status.Ok)
        self.assertEqual(call_count, 2)
        self.request.ResetToSwitchNextUrl.assert_called_once()
        self.handler.assert_called_once_with(self.task)
        self.assertEqual(1, len(self.pool.retire_calls))

    def test_failure_exhausts_budget_and_notifies_once_and_retires_on_timeout(self):
        self.request.resetCnt = 2
        timeout_exc = server_module.ClassifyRequestError.__globals__["exceptions"].Timeout("测试超时")
        self.server.Get = AsyncMock(side_effect=timeout_exc)
        asyncio.run(self.server._Send(self.task, 0, self.pool))
        self.assertEqual(self.server.Get.call_count, 3)
        self.assertEqual(self.request.ResetToSwitchNextUrl.call_count, 2)
        self.assertEqual(self.task.status, Status.TimeOut)
        self.handler.assert_called_once_with(self.task)
        self.assertEqual(3, len(self.pool.retire_calls))

    def test_zero_retries_attempts_once(self):
        self.request.resetCnt = 0
        timeout_exc = server_module.ClassifyRequestError.__globals__["exceptions"].Timeout("测试超时")
        self.server.Get = AsyncMock(side_effect=timeout_exc)
        asyncio.run(self.server._Send(self.task, 0, self.pool))
        self.server.Get.assert_called_once()
        self.request.ResetToSwitchNextUrl.assert_not_called()

    def test_first_success_does_not_retry(self):
        async def ok_get(task, *args):
            task.res = SimpleNamespace(raw=SimpleNamespace(infos={}, content=b"", status_code=200))

        self.server.Get = AsyncMock(side_effect=ok_get)
        asyncio.run(self.server._Send(self.task, 0, self.pool))
        self.server.Get.assert_called_once()
        self.request.ResetToSwitchNextUrl.assert_not_called()
        self.handler.assert_called_once()

    def test_http_methods_forward_request_timeout_and_json(self):
        for method in ("Get", "Post", "Put"):
            for timeout in (2, 3, 7, 10):
                for payload in (None, {"k": "v"}):
                    with self.subTest(method=method, timeout=timeout, has_json=payload is not None):
                        self.request.timeout = timeout
                        self.request.json = payload
                        task = Task(self.request)
                        send = AsyncMock(return_value=SimpleNamespace(content=b"", infos={}))
                        task._session = SimpleNamespace(**{method.lower(): send})
                        asyncio.run(getattr(self.server, method)(task))
                        self.assertEqual(send.call_args.kwargs["timeout"], timeout)
                        if payload is None:
                            self.assertNotIn("json", send.call_args.kwargs)
                        else:
                            self.assertEqual(send.call_args.kwargs["json"], payload)

    def test_download_handler_uses_stream_and_none_timeout(self):
        handler = DownloadBookHandler()

        async def empty_iter():
            if False:
                yield b""

        response = SimpleNamespace(
            headers={},
            infos={},
            status_code=500,
            aiter_content=empty_iter,
            aclose=AsyncMock(),
        )
        task = Task(self.request, backParam=1)
        task._session = SimpleNamespace(get=AsyncMock(return_value=response))
        with patch.object(user_handler, "TaskBase") as base:
            asyncio.run(handler(task))
        self.assertIsNone(task._session.get.call_args.kwargs["timeout"])
        self.assertTrue(task._session.get.call_args.kwargs["stream"])
        response.aclose.assert_awaited_once()
        base.taskObj.downloadBack.emit.assert_called_once_with(1, -Status.Error, 0, b"")

    def test_download_handler_save_error_does_not_emit_success(self):
        handler = DownloadBookHandler()
        self.request.savePath = "fake_out.jpg"
        self.request.cachePath = ""

        async def one_chunk():
            yield b"\xff\xd8\xff\xe0" + b"\x00" * 30

        response = SimpleNamespace(
            headers={"Content-Length": "34"},
            infos={},
            status_code=200,
            aiter_content=one_chunk,
            aclose=AsyncMock(),
        )
        task = Task(self.request, backParam=7)
        task._session = SimpleNamespace(get=AsyncMock(return_value=response))
        with (
            patch.object(user_handler, "TaskBase") as base,
            patch.object(user_handler.ToolUtil, "GetPictureSize", return_value=(10, 10, "jpg", False)),
            patch.object(user_handler.ToolUtil, "SaveDownloadPicture", side_effect=OSError("disk full")),
        ):
            asyncio.run(handler(task))
        emitted_args = [call.args for call in base.taskObj.downloadBack.emit.call_args_list]
        self.assertIn((7, -2, 34, b""), emitted_args)
        self.assertFalse(any(args[1] == 0 and args[3] != b"" for args in emitted_args))

    def test_speed_test_handler_forwards_timeout(self):
        handler = SpeedTestHandler()
        for timeout in (2, 3, 7, 10):
            with self.subTest(timeout=timeout):
                self.request.timeout = timeout
                fake_resp = SimpleNamespace(headers={"Content-Length": "0"}, content=b"")
                fake_session = MagicMock()
                fake_session.get = AsyncMock(return_value=fake_resp)
                fake_session.__aenter__ = AsyncMock(return_value=fake_session)
                fake_session.__aexit__ = AsyncMock(return_value=False)
                with patch.object(user_handler.requests2, "AsyncSession", return_value=fake_session):
                    asyncio.run(handler(Task(self.request)))
                self.assertEqual(fake_session.get.call_args.kwargs["timeout"], timeout)

    def test_offline_notifies_once_without_transport(self):
        server_module.QtOwner.return_value.isOfflineModel = True
        self.server.Get = AsyncMock()
        with patch.object(server_module, "TaskBase") as base:
            asyncio.run(self.server._Send(self.task, 0, self.pool))
        base.taskObj.taskBack.emit.assert_called_once()
        self.handler.assert_not_called()
        self.server.Get.assert_not_called()


class ReqAndDohTests(unittest.TestCase):
    def setUp(self):
        self.orig_doh = QtOwner().dohIpDict
        QtOwner().dohIpDict = {
            "picaapi.picacomic.com": ["1.1.1.1"],
            "storage-b.picacomic.com": ["2.2.2.2"],
            "bika-api.jpacg.cc": ["3.3.3.3"],
            "bika2-img.jpacg.cc": ["4.4.4.4"],
        }
        self.addCleanup(setattr, QtOwner(), "dohIpDict", self.orig_doh)

    def test_download_req_sets_connect_and_low_speed_timeouts(self):
        with (
            patch.object(Setting.ProxyImgSelectIndex, "_value", 1),
            patch.object(Setting.EnableDoh, "_value", 0),
        ):
            r = req.DownloadBookReq("https://storage-b.picacomic.com/static/a.jpg")
        self.assertEqual(r.curl_opt[CurlOpt.CONNECTTIMEOUT], r.timeout)
        self.assertEqual(r.curl_opt[CurlOpt.LOW_SPEED_LIMIT], 1)
        self.assertEqual(r.curl_opt[CurlOpt.LOW_SPEED_TIME], 5)

    def test_doh_applies_to_direct_and_reverse_proxy_not_cf_ip_shunts(self):
        with (
            patch.object(Setting.EnableDoh, "_value", 1),
            patch.object(Setting.ProxyIpValue, "_value", "9.9.9.9, 8.8.8.8"),
        ):
            # 分流 1（直连）：启用 DoH
            with patch.object(Setting.ProxySelectIndex, "_value", 1), patch.object(Setting.ProxyImgSelectIndex, "_value", 1):
                r1 = req.CategoryReq()
                self.assertTrue(r1.isDohIp)
                self.assertEqual(r1.ipList, ["1.1.1.1"])

            # 分流 2/3（固定 CF IP）与分流 4（自选 IP）：不被 DoH 覆盖
            for idx in (2, 3, 4):
                with patch.object(Setting.ProxySelectIndex, "_value", idx), patch.object(Setting.ProxyImgSelectIndex, "_value", idx):
                    r_fixed = req.CategoryReq()
                    self.assertFalse(r_fixed.isDohIp)
                    self.assertEqual(r_fixed.ipList, GlobalConfig.GetAddress(idx))

            # 分流 5/6（反代域名）：解析反代域名的 DoH IP
            with patch.object(Setting.ProxySelectIndex, "_value", 5), patch.object(Setting.ProxyImgSelectIndex, "_value", 6):
                r5 = req.CategoryReq()
                self.assertTrue(r5.isDohIp)
                self.assertEqual(r5.GetTargetHost(), GlobalConfig.ProxyApiDomain.value)
                self.assertEqual(r5.ipList, ["3.3.3.3"])

                r6 = req.DownloadBookReq("https://storage-b.picacomic.com/static/a.jpg")
                self.assertTrue(r6.isDohIp)
                self.assertEqual(r6.GetTargetHost(), GlobalConfig.ProxyImgDomain2.value)
                self.assertEqual(r6.ipList, ["4.4.4.4"])

    def test_doh_parse_answer_ips_filters_invalid_and_loopback(self):
        answers = [
            {"type": 1, "data": "127.0.0.1"},
            {"type": 1, "data": "169.254.1.1"},
            {"type": 28, "data": "2606:4700::1"},
            {"type": 1, "data": "not-an-ip"},
            {"type": 1, "data": "104.21.91.145"},
            {"type": "A", "data": "188.114.98.153"},
            {"type": 1, "data": "104.21.91.145"},
        ]
        self.assertEqual(
            req.DnsOverHttpsReq.ParseAnswerIps(answers),
            ["104.21.91.145", "188.114.98.153"],
        )

    def test_global_config_update_setting_and_cloudflare_domains(self):
        self.assertIn("parse3.jpacg.cc", GlobalConfig.OtherCloudflareDomain.value)
        self.assertIn("macapi1.com", GlobalConfig.OtherCloudflareDomain.value)
        self.assertFalse(GlobalConfig.UpdateSetting("invalid_line\nVer=1\n"))


if __name__ == "__main__":
    unittest.main()
