import asyncio
import json
import pickle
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

    def test_doh_parse_answer_ips_ipv6_filters_and_normalizes(self):
        answers = [
            {"type": 28, "data": "::1"},
            {"type": 28, "data": "fe80::1"},
            {"type": 28, "data": "::"},
            {"type": 28, "data": "ff02::1"},
            {"type": 1, "data": "104.21.91.145"},
            {"type": 28, "data": "not-an-ip"},
            {"type": 28, "data": "2606:4700:0000::1"},
            {"type": "AAAA", "data": "2606:4700::1"},
            {"type": 28, "data": "2a06:98c1:3120::1"},
        ]
        self.assertEqual(
            req.DnsOverHttpsReq.ParseAnswerIps(answers, "AAAA"),
            ["2606:4700::1", "2a06:98c1:3120::1"],
        )

    def test_doh_ipv6_resolve_formats_brackets(self):
        QtOwner().dohIpDict = {
            "picaapi.picacomic.com": ["2606:4700::1", "2a06:98c1:3120::1"],
        }
        with (
            patch.object(Setting.EnableDoh, "_value", 1),
            patch.object(Setting.ProxySelectIndex, "_value", 1),
            patch.object(Setting.ProxyImgSelectIndex, "_value", 1),
        ):
            r = req.CategoryReq()
        self.assertTrue(r.isDohIp)
        self.assertIn(
            "picaapi.picacomic.com:443:[2606:4700::1],[2a06:98c1:3120::1]",
            r.curl_opt[CurlOpt.RESOLVE],
        )

    def test_doh_prefer_ipv6_returns_aaaa_when_available(self):
        doh_req = req.DnsOverHttpsReq(
            "picaapi.picacomic.com",
            ["https://doh1.example/dns-query", "https://doh2.example/dns-query"],
            preferIpv6=True,
        )
        self.assertEqual(doh_req.recordType, "AAAA")
        self.assertTrue(doh_req.fallbackToIpv4)
        self.assertTrue(doh_req.url.endswith("?name=picaapi.picacomic.com&type=AAAA"))

        task = Task(doh_req, backParam=11)
        task.status = Status.Ok
        payload = json.dumps({"Status": 0, "Answer": [{"type": 28, "data": "2606:4700::1"}]}).encode()
        task.res = SimpleNamespace(raw=SimpleNamespace(status_code=200, content=payload), GetText=lambda: payload.decode())

        with (
            patch.object(user_handler, "Server") as mock_server,
            patch.object(user_handler, "TaskBase") as base,
        ):
            user_handler.DnsOverHttpsReqHandler()(task)

        mock_server.return_value.Send.assert_not_called()
        base.taskObj.taskBack.emit.assert_called_once()
        emitted = pickle.loads(base.taskObj.taskBack.emit.call_args.args[1])
        self.assertEqual(emitted["st"], Status.Ok)
        self.assertEqual(emitted["recordType"], "AAAA")
        self.assertEqual(
            req.DnsOverHttpsReq.ParseAnswerIps(emitted["Answer"], emitted["recordType"]),
            ["2606:4700::1"],
        )

    def test_doh_prefer_ipv6_falls_back_to_ipv4_on_empty_aaaa(self):
        doh_req = req.DnsOverHttpsReq(
            "bika-api.jpacg.cc",
            ["https://doh1.example/dns-query", "https://doh2.example/dns-query"],
            preferIpv6=True,
        )
        # 模拟已经切到第二个 DoH 节点并收到合法 200 但无 AAAA 记录
        doh_req.ResetToSwitchNextUrl()
        doh_req.resetCnt = 0
        task = Task(doh_req, backParam=12)
        task.status = Status.Ok
        payload = json.dumps({"Status": 0, "Answer": []}).encode()
        task.res = SimpleNamespace(raw=SimpleNamespace(status_code=200, content=payload), GetText=lambda: payload.decode())

        with (
            patch.object(user_handler, "Server") as mock_server,
            patch.object(user_handler, "TaskBase") as base,
        ):
            user_handler.DnsOverHttpsReqHandler()(task)

        base.taskObj.taskBack.emit.assert_not_called()
        mock_server.return_value.Send.assert_called_once_with(doh_req, backParam=12)
        self.assertEqual(doh_req.recordType, "A")
        self.assertFalse(doh_req.fallbackToIpv4)
        # 优先保留刚才连通的 doh2 节点查 A 记录，doh1 作为备选
        self.assertEqual(doh_req.url, "https://doh2.example/dns-query?name=bika-api.jpacg.cc&type=A")
        self.assertEqual(doh_req.resetUrl, ["https://doh1.example/dns-query?name=bika-api.jpacg.cc&type=A"])

    def test_doh_prefer_ipv6_accepts_direct_ipv4_answer_without_extra_request(self):
        doh_req = req.DnsOverHttpsReq(
            "bika-api.jpacg.cc",
            ["https://doh1.example/dns-query"],
            preferIpv6=True,
        )
        task = Task(doh_req, backParam=13)
        task.status = Status.Ok
        payload = json.dumps({"Status": 0, "Answer": [{"type": 1, "data": "104.21.91.145"}]}).encode()
        task.res = SimpleNamespace(raw=SimpleNamespace(status_code=200, content=payload), GetText=lambda: payload.decode())

        with (
            patch.object(user_handler, "Server") as mock_server,
            patch.object(user_handler, "TaskBase") as base,
        ):
            user_handler.DnsOverHttpsReqHandler()(task)

        mock_server.return_value.Send.assert_not_called()
        emitted = pickle.loads(base.taskObj.taskBack.emit.call_args.args[1])
        self.assertEqual(emitted["st"], Status.Ok)
        self.assertEqual(emitted["recordType"], "A")

    def test_doh_prefer_ipv6_falls_back_to_ipv4_after_all_aaaa_http_errors(self):
        doh_req = req.DnsOverHttpsReq(
            "picaapi.picacomic.com",
            ["https://doh1.example/dns-query"],
            preferIpv6=True,
        )
        doh_req.resetCnt = -1
        task = Task(doh_req, backParam=14)
        task.status = Status.Ok
        task.res = SimpleNamespace(raw=SimpleNamespace(status_code=500, content=b""), GetText=lambda: "")

        with (
            patch.object(user_handler, "Server") as mock_server,
            patch.object(user_handler, "TaskBase") as base,
        ):
            user_handler.DnsOverHttpsReqHandler()(task)

        base.taskObj.taskBack.emit.assert_not_called()
        mock_server.return_value.Send.assert_called_once_with(doh_req, backParam=14)
        self.assertEqual(doh_req.recordType, "A")
        self.assertFalse(doh_req.fallbackToIpv4)

    def test_doh_prefer_ipv6_does_not_fallback_when_all_network_timed_out(self):
        doh_req = req.DnsOverHttpsReq(
            "picaapi.picacomic.com",
            ["https://doh1.example/dns-query"],
            preferIpv6=True,
        )
        task = Task(doh_req, backParam=15)
        task.status = Status.TimeOut
        task.res = SimpleNamespace(raw=None, GetText=lambda: "")

        with (
            patch.object(user_handler, "Server") as mock_server,
            patch.object(user_handler, "TaskBase") as base,
        ):
            user_handler.DnsOverHttpsReqHandler()(task)

        mock_server.return_value.Send.assert_not_called()
        emitted = pickle.loads(base.taskObj.taskBack.emit.call_args.args[1])
        self.assertEqual(emitted["st"], Status.TimeOut)

    def test_global_config_update_setting_and_cloudflare_domains(self):
        self.assertIn("parse3.jpacg.cc", GlobalConfig.OtherCloudflareDomain.value)
        self.assertIn("macapi1.com", GlobalConfig.OtherCloudflareDomain.value)
        self.assertFalse(GlobalConfig.UpdateSetting("invalid_line\nVer=1\n"))

    def test_login_proxy_doh_ipv6_toggle_and_summary(self):
        from view.user.login_proxy_new_widget import LoginProxyNewWidget

        self.assertEqual(
            LoginProxyNewWidget._FormatRouteIpSummary(["2606:4700::1", "2a06:98c1::1"]),
            "2606:4700::1 +1",
        )
        self.assertEqual(
            LoginProxyNewWidget._FormatRouteIpSummary(["1.1.1.1", "2.2.2.2"]),
            "1.1.1.1, 2.2.2.2",
        )

        widget = object.__new__(LoginProxyNewWidget)
        widget.maxNum = 7
        widget.cdnIndex = 4
        widget.maxSelectIp = 2
        widget.apiRouteBaseText = {}
        widget.imgRouteBaseText = {}
        widget.dohQueryGen = 0
        widget.lastDohQueryUrl = ""
        widget.lastDohPreferIpv6 = False
        widget.pendingDohHosts = {"picaapi.picacomic.com"}
        widget.owner = SimpleNamespace(
            dohBox=SimpleNamespace(isChecked=lambda: True),
            dohIpv6Box=SimpleNamespace(isChecked=lambda: True, setEnabled=Mock()),
            dohLine=SimpleNamespace(text=lambda: "https://doh.example/dns-query"),
            AddHttpTask=Mock(),
        )
        fake_setting_view = SimpleNamespace(
            CheckButtonEvent=lambda item, btn: item.SetValue(int(btn.isChecked()))
        )

        with (
            patch.object(Setting, "SaveSettingV"),
            patch.object(Setting.EnableDoh, "_value", 1),
            patch.object(Setting.DohPreferIpv6, "_value", 0),
            patch("view.user.login_proxy_new_widget.QtOwner") as mock_owner,
        ):
            mock_owner.return_value = SimpleNamespace(
                settingView=fake_setting_view,
                dohIpDict={"picaapi.picacomic.com": ["1.1.1.1"]},
            )
            widget.SwitchDohIpv6Box()
            self.assertEqual(Setting.DohPreferIpv6.value, 1)
            self.assertEqual(mock_owner.return_value.dohIpDict, {})
            self.assertTrue(widget.owner.AddHttpTask.called)
            first_req = widget.owner.AddHttpTask.call_args_list[0].args[0]
            self.assertIsInstance(first_req, req.DnsOverHttpsReq)
            self.assertEqual(first_req.recordType, "AAAA")
            self.assertTrue(first_req.fallbackToIpv4)

    def test_update_route_text_shows_fixed_ips_for_routes_2_and_3(self):
        from view.user.login_proxy_new_widget import LoginProxyNewWidget

        class _FakeRadio:
            def __init__(self, text):
                self._text = text
                self._tooltip = ""

            def text(self):
                return self._text

            def setText(self, text):
                self._text = text

            def setToolTip(self, tip):
                self._tooltip = tip

        widget = object.__new__(LoginProxyNewWidget)
        widget.maxNum = 7
        widget.cdnIndex = 4
        widget.apiRouteBaseText = {1: "分流1", 2: "分流2", 3: "分流3", 5: "JP反代分流", 6: "US反代分流"}
        widget.imgRouteBaseText = {1: "分流1", 2: "分流2", 3: "分流3", 5: "JP反代分流", 6: "US反代分流"}
        owner = SimpleNamespace()
        for i in (1, 2, 3, 5, 6):
            setattr(owner, f"radioButton_{i}", _FakeRadio(widget.apiRouteBaseText[i]))
            setattr(owner, f"radio_img_{i}", _FakeRadio(widget.imgRouteBaseText[i]))
        widget.owner = owner

        with (
            patch.object(Setting.EnableDoh, "_value", 0),
            patch("view.user.login_proxy_new_widget.QtOwner", return_value=SimpleNamespace(dohIpDict={"picaapi.picacomic.com": ["1.1.1.1"]})),
        ):
            widget.UpdateRouteDohText()

        addr2 = GlobalConfig.GetAddress(2)[0]
        addr3 = GlobalConfig.GetAddress(3)[0]
        self.assertEqual(owner.radioButton_1.text(), "分流1")
        self.assertEqual(owner.radioButton_2.text(), f"分流2 ({addr2})")
        self.assertEqual(owner.radioButton_3.text(), f"分流3 ({addr3})")
        self.assertEqual(owner.radio_img_2.text(), f"分流2 ({addr2})")
        self.assertEqual(owner.radio_img_3.text(), f"分流3 ({addr3})")
        self.assertEqual(owner.radioButton_2._tooltip, f"picaapi.picacomic.com: {addr2}")
        self.assertEqual(owner.radio_img_3._tooltip, f"storage-b.picacomic.com: {addr3}")

    def test_routes_2_and_3_use_address_ipv6_when_prefer_ipv6_enabled(self):
        with patch.object(Setting.DohPreferIpv6, "_value", 0):
            self.assertEqual(GlobalConfig.GetAddress(2), [GlobalConfig.Address.value[0]])
            self.assertEqual(GlobalConfig.GetImageAdress(3), [GlobalConfig.Address.value[1]])

        with (
            patch.object(Setting.DohPreferIpv6, "_value", 1),
            patch.object(Setting.EnableDoh, "_value", 0),
            patch.object(Setting.ProxySelectIndex, "_value", 2),
            patch.object(Setting.ProxyImgSelectIndex, "_value", 3),
        ):
            ipv6_2 = GlobalConfig.AddressIpv6.value[0]
            ipv6_3 = GlobalConfig.AddressIpv6.value[1]
            self.assertEqual(GlobalConfig.GetAddress(2), [ipv6_2])
            self.assertEqual(GlobalConfig.GetImageAdress(3), [ipv6_3])

            api_req = req.CategoryReq()
            self.assertFalse(api_req.isDohIp)
            self.assertEqual(api_req.ipList, [ipv6_2])
            self.assertIn(f"picaapi.picacomic.com:443:[{ipv6_2}]", api_req.curl_opt[CurlOpt.RESOLVE])

            img_req = req.DownloadBookReq("https://storage-b.picacomic.com/static/a.jpg")
            self.assertFalse(img_req.isDohIp)
            self.assertEqual(img_req.ipList, [ipv6_3])
            self.assertIn(f"storage-b.picacomic.com:443:[{ipv6_3}]", img_req.curl_opt[CurlOpt.RESOLVE])

        # AddressIpv6 为空时安全回退到 IPv4
        with (
            patch.object(Setting.DohPreferIpv6, "_value", 1),
            patch.object(GlobalConfig.AddressIpv6, "value", []),
        ):
            self.assertEqual(GlobalConfig.GetAddress(2), [GlobalConfig.Address.value[0]])

    def test_ech_timer_timeout_does_not_refetch_doh(self):
        from view.user.login_new_view import LoginNewView

        view = SimpleNamespace(
            timer=Mock(),
            InitEchConfig=Mock(),
            proxyWidget=SimpleNamespace(InitDohDns=Mock()),
        )

        LoginNewView.Init(view)
        view.timer.start.assert_called_once()
        view.InitEchConfig.assert_called_once()
        view.proxyWidget.InitDohDns.assert_called_once_with(force=True)

        view.InitEchConfig.reset_mock()
        view.proxyWidget.InitDohDns.reset_mock()

        LoginNewView.HourTimeOut(view)
        view.InitEchConfig.assert_called_once()
        view.proxyWidget.InitDohDns.assert_not_called()


if __name__ == "__main__":
    unittest.main()
