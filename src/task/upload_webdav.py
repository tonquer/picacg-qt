import os
import urllib.parse

import requests

from task.task_upload import UpLoadBase
from webdav3.client import Client
import webdav3.exceptions as WebdavEx

from tools.log import Log
from tools.status import Status
from tools.str import Str


class Unauthorized(WebdavEx.WebDavException):
    def __init__(self, user):
        self.user = user

    def __str__(self):
        return "User '{name}' unauthorized".format(name=self.user)


def execute_request2(self, action, path, data=None, headers_ext=None):
    """Generate request to WebDAV server for specified action and path and execute it.

    :param action: the action for WebDAV server which should be executed.
    :param path: the path to resource for action
    :param data: (optional) Dictionary or list of tuples ``[(key, value)]`` (will be form-encoded), bytes,
                 or file-like object to send in the body of the :class:`Request`.
    :param headers_ext: (optional) the addition headers list witch should be added to basic HTTP headers for
                        the specified action.
    :return: HTTP response of request.
    """
    response = self.session.request(
        method=self.requests[action],
        url=self.get_url(path),
        auth=(self.webdav.login, self.webdav.password) if (not self.webdav.token and not self.session.auth)
                                                          and (
                                                                  self.webdav.login and self.webdav.password) else None,
        headers=self.get_headers(action, headers_ext),
        timeout=self.timeout,
        cert=(self.webdav.cert_path, self.webdav.key_path) if (
                self.webdav.cert_path and self.webdav.key_path) else None,
        data=data,
        proxies = {"http":None, "https":None},
        stream=True,
        verify=self.verify
    )
    if response.status_code == 507:
        raise WebdavEx.NotEnoughSpace()
    if response.status_code == 404:
        raise WebdavEx.RemoteResourceNotFound(path=path)
    if response.status_code == 405:
        raise WebdavEx.MethodNotSupported(name=action, server=self.webdav.hostname)
    if response.status_code == 401:
        raise Unauthorized(user=self.webdav.login)
    if response.status_code >= 400:
        raise WebdavEx.ResponseErrorCode(url=self.get_url(path), code=response.status_code, message=response.content)
    return response


Client.execute_request = execute_request2


class WebdavClient(UpLoadBase):
    def __init__(self):
        UpLoadBase.__init__(self)
        pass

    def Init(self, nasInfo):
        from view.nas.nas_item import NasInfoItem
        assert isinstance(nasInfo, NasInfoItem)
        self.DisConnect()
        rawAddress = (nasInfo.address or "").strip()
        if nasInfo.port:
            parsed = urllib.parse.urlsplit(rawAddress)
            if parsed.hostname:
                host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
                auth = ""
                if parsed.username:
                    auth = parsed.username
                    if parsed.password is not None:
                        auth += f":{parsed.password}"
                    auth += "@"
                netloc = f"{auth}{host}:{nasInfo.port}"
                self.address = urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
            else:
                self.address = rawAddress
        else:
            self.address = rawAddress
        self.password = nasInfo.passwd
        self.username = nasInfo.user

        options = {
            'webdav_hostname': self.address,
            'webdav_login': self.username,
            'webdav_password': self.password,
            'webdav_timeout': 10,
            'disable_check': True,   # 有的网盘不支持check功能
        }
        self.client = Client(options)
        self.client.verify = True

    def DisConnect(self):
        client = getattr(self, "client", None)
        if client is not None:
            session = getattr(client, "session", None)
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
            self.client = None

    def Connect(self):
        try:
            self.client.timeout = 10
            self.client.list()
        except Exception as es:
            Log.Error(es)
            return self.GetExceptionSt(es)
        finally:
            self.DisConnect()
        return Str.Ok

    def TestConnect(self):
        try:
            self.client.timeout = 10
            self.client.list()
        except Exception as es:
            Log.Error(es)
            return self.GetExceptionSt(es), ""
        finally:
            self.DisConnect()
        return Str.Ok, ""

    def Upload(self, localPath, remotePath):
        try:
            if not os.path.isfile(localPath):
                return Str.FileError
            cleanRemotePath = "/".join(p for p in remotePath.replace("\\", "/").split("/") if p)
            if cleanRemotePath:
                st = self.CheckAndCreateDir(cleanRemotePath)
                if st != Str.Ok:
                    return st
            fileName = os.path.basename(localPath)
            remoteFile = f"{cleanRemotePath}/{fileName}" if cleanRemotePath else fileName
            self.client.timeout = (10, 300)
            self.client.upload(remoteFile, localPath)
            os.remove(localPath)
        except Exception as es:
            Log.Error(es)
            return self.GetExceptionSt(es)
        finally:
            self.DisConnect()
        return Str.Ok

    def CheckAndCreateDir(self, remotePath):
        parts = [p for p in remotePath.replace("\\", "/").split("/") if p]
        current = ""
        for part in parts:
            current = f"{current}/{part}" if current else part
            try:
                self.client.mkdir(current)
            except WebdavEx.MethodNotSupported:
                # 多数 WebDAV 服务对已存在目录返回 405 Method Not Allowed
                continue
            except WebdavEx.ResponseErrorCode as es:
                if getattr(es, "code", None) in (301, 302, 405):
                    continue
                Log.Error(es)
                return Str.CvMkdirFail
            except Exception as es:
                Log.Error(es)
                return Str.CvMkdirFail
        return Str.Ok

    def GetExceptionSt(self, es):
        inner = getattr(es, "exception", es)
        if isinstance(es, WebdavEx.NotEnoughSpace):
            return Str.CvNotSpace
        elif isinstance(es, WebdavEx.NoConnection):
            return Str.CvNotConnect
        elif isinstance(es, WebdavEx.MethodNotSupported):
            return Str.CvNotSupport
        elif isinstance(es, Unauthorized):
            return Str.CvAuthError
        elif isinstance(inner, requests.exceptions.ConnectTimeout):
            return Status.ConnectErr
        elif isinstance(inner, requests.exceptions.ReadTimeout):
            return Status.TimeOut
        elif isinstance(inner, requests.exceptions.SSLError):
            if "WSAECONNRESET" in repr(inner) or "WSAECONNRESET" in repr(es):
                return Status.ResetErr
            else:
                return Status.SSLErr
        elif isinstance(inner, requests.exceptions.ProxyError):
            return Status.ProxyError
        elif isinstance(inner, ConnectionResetError):
            return Status.ResetErr
        else:
            return Str.Error


if __name__ == "__main__":
    w = WebdavClient()
    from view.nas.nas_item import NasInfoItem
    a = NasInfoItem()
    a.address = "https://app.koofr.net/dav/onedrive"
    a.user = "test"
    a.passwd = "test"
    a.port = 0
    w.Init(a)
    w.Connect()
    w.CheckAndCreateDir("test")