import threading
import urllib.parse
import urllib.request
import weakref
from queue import Queue

import websocket

from config import config
from config.setting import Setting
from tools.log import Log


def _BuildWsProxyKwargs():
    if not Setting.ChatProxy.value:
        return {}
    proxyIndex = Setting.IsHttpProxy.value
    raw = ""
    proxyType = None
    if proxyIndex == 1 and Setting.HttpProxy.value:
        raw = Setting.HttpProxy.value.strip()
        proxyType = "http"
    elif proxyIndex == 2 and Setting.Sock5Proxy.value:
        raw = Setting.Sock5Proxy.value.strip()
        proxyType = "socks5"
    elif proxyIndex == 3:
        proxies = urllib.request.getproxies()
        if isinstance(proxies, dict):
            raw = (proxies.get("https") or proxies.get("http") or "").strip()
            if raw:
                proxyType = "http"
            elif proxies.get("socks"):
                raw = proxies["socks"].strip()
                proxyType = "socks5"
    if not raw:
        return {}
    if "://" not in raw:
        raw = f"{proxyType or 'http'}://{raw}"
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return {}
    if not parsed.hostname:
        return {}
    scheme = (parsed.scheme or "").lower()
    if scheme.startswith("socks5"):
        proxyType = "socks5"
    elif scheme.startswith("socks4"):
        proxyType = "socks4"
    elif not proxyType:
        proxyType = "http"
    defaultPort = 1080 if proxyType.startswith("socks") else 80
    try:
        port = parsed.port or defaultPort
    except ValueError:
        return {}
    kwargs = {
        "http_proxy_host": parsed.hostname,
        "http_proxy_port": port,
        "proxy_type": proxyType,
    }
    if parsed.username or parsed.password:
        kwargs["http_proxy_auth"] = (
            urllib.parse.unquote(parsed.username or ""),
            urllib.parse.unquote(parsed.password or ""),
        )
    return kwargs


class ChatWebSocket:
    def __init__(self, parent):
        self._parent = weakref.ref(parent)
        self.ws = None
        self._lock = threading.Lock()
        self._closing = False
        self._inQueue = Queue()
        self.sendThread = threading.Thread(target=self.SendDataRun)
        self.sendThread.name = "ChatSendThread"
        self.sendThread.daemon = True
        self.sendThread.start()

    @property
    def parent(self):
        return self._parent()

    def _Emit(self, taskType, payload):
        parent = self.parent
        if parent is not None:
            parent.websocket.emit(taskType, payload)

    def Stop(self):
        self.Close()
        self._inQueue.put("")
        return

    def SendDataRun(self):
        while True:
            task = self._inQueue.get(True)
            self._inQueue.task_done()
            try:
                if task == "":
                    break
                self._SendData(task)
            except Exception as es:
                Log.Error(es)

    def _SendData(self, data):
        if not self._Send(data):
            parent = self.parent
            if parent is not None:
                self._Emit(parent.ErrorMsg, "WebSocket not connected")
            return
        parent = self.parent
        if parent is None:
            return
        if "send_image" in data:
            Log.Info("ws: send img success")
            self._Emit(parent.SendImg, data)
        else:
            self._Emit(parent.SendMsg2, data)
        return

    def _Send(self, msg):
        try:
            with self._lock:
                ws = self.ws
            if ws:
                ws.send(msg)
                return True
        except Exception as es:
            Log.Error(es)
        return False

    def Send(self, data):
        self._inQueue.put(data)
        return

    def on_message(self, ws, message):
        parent = self.parent
        if parent is not None:
            self._Emit(parent.Msg, message)

    def on_error(self, ws, error):
        parent = self.parent
        if parent is not None:
            self._Emit(parent.ErrorMsg, str(error))
        Log.Warn(error)

    def on_close(self, ws, *args):
        parent = self.parent
        if parent is not None:
            self._Emit(parent.Leave, "")
        Log.Warn("close ws:{}".format(ws.url))

    def on_open(self, ws):
        parent = self.parent
        if parent is not None:
            self._Emit(parent.Enter, "")

    def Start(self, url):
        url = url.replace("https", "wss", 1) if url.startswith("https") else url.replace("http", "ws", 1)
        url = url + "/socket.io/?EIO=3&transport=websocket"
        with self._lock:
            self._closing = False

        def Run():
            ws = websocket.WebSocketApp(url,
                                        on_open=self.on_open,
                                        on_message=self.on_message,
                                        on_error=self.on_error,
                                        on_close=self.on_close)
            with self._lock:
                if self._closing:
                    return
                self.ws = ws
            try:
                proxyKwargs = _BuildWsProxyKwargs()
                ws.run_forever(ping_interval=30, **proxyKwargs)
            except Exception as es:
                Log.Error(es)
                self.on_error(ws, es)
            finally:
                with self._lock:
                    if self.ws is ws:
                        self.ws = None

        thread = threading.Thread(target=Run)
        thread.daemon = True
        thread.start()

    def Close(self):
        with self._lock:
            self._closing = True
            ws = self.ws
            self.ws = None
        if ws:
            try:
                ws.close()
            except Exception as es:
                Log.Error(es)
