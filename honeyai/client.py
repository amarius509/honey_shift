"""Client HTTP pentru API-ul HoneyShare, cu cheia HoneyAI (X-HoneyAI-Key).

Acceptă orice obiect „session” cu .get/.post compatibil requests (în teste: TestClient FastAPI).
"""
import requests


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message


class HttpApi:
    def __init__(self, base_url, key="", timeout=15, session=None):
        self.base = base_url.rstrip("/") if base_url else ""
        self.key = key
        self.timeout = timeout
        self.http = session or requests

    def _headers(self):
        return {"X-HoneyAI-Key": self.key} if self.key else {}

    def _handle(self, r):
        if r.status_code >= 400:
            try:
                msg = r.json().get("message") or r.json().get("detail") or r.text
            except ValueError:
                msg = r.text
            raise ApiError(r.status_code, str(msg)[:300])
        return r.json()

    def get(self, path, params=None):
        try:
            return self._handle(self.http.get(self.base + path, params=params, headers=self._headers(),
                                              **({} if self.base == "" else {"timeout": self.timeout})))
        except requests.RequestException as e:
            raise ApiError(0, f"backend indisponibil: {e.__class__.__name__}")

    def post(self, path, json=None):
        try:
            return self._handle(self.http.post(self.base + path, json=json, headers=self._headers(),
                                               **({} if self.base == "" else {"timeout": self.timeout})))
        except requests.RequestException as e:
            raise ApiError(0, f"backend indisponibil: {e.__class__.__name__}")
