import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

_CSRF_PARAM_RE = re.compile(r'name=["\']csrf_param["\']\s+content=["\']([^"\']+)["\']')
_CSRF_TOKEN_RE = re.compile(r'name=["\']csrf_token["\']\s+content=["\']([^"\']+)["\']')


class HuaweiClientError(Exception):
    """Base exception for Huawei router HTTP client errors."""


class HuaweiAuthError(HuaweiClientError):
    """Raised when SCRAM-SHA256 authentication fails."""


def parse_csrf_meta(html: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract csrf_param and csrf_token meta tags from the router login HTML."""
    param_match = _CSRF_PARAM_RE.search(html or "")
    token_match = _CSRF_TOKEN_RE.search(html or "")
    return (
        param_match.group(1) if param_match else None,
        token_match.group(1) if token_match else None,
    )


def compute_scram_client_proof(
    password: str,
    salt_hex: str,
    iterations: int,
    first_nonce: str,
    server_nonce: str,
    inverted_hmac: bool = True,
) -> str:
    """Compute SCRAM-SHA256 client proof for Huawei HarmonyOS/HiLink routers.

    Huawei's web UI uses inverted HMAC argument order in its JS crypto helper
    (`HmacSHA256(saltedPassword, "Client Key")` and `HmacSHA256(storedKey, authMsg)`).
    Set `inverted_hmac=False` for standard RFC 5802 ordering as a fallback.
    """
    salt = bytes.fromhex(salt_hex)
    salted_password = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        int(iterations),
    )
    auth_message = f"{first_nonce},{server_nonce},{server_nonce}".encode("utf-8")

    if inverted_hmac:
        client_key = hmac.new(b"Client Key", salted_password, hashlib.sha256).digest()
        stored_key = hashlib.sha256(client_key).digest()
        signature = hmac.new(auth_message, stored_key, hashlib.sha256).digest()
    else:
        client_key = hmac.new(salted_password, b"Client Key", hashlib.sha256).digest()
        stored_key = hashlib.sha256(client_key).digest()
        signature = hmac.new(stored_key, auth_message, hashlib.sha256).digest()

    return bytes(a ^ b for a, b in zip(client_key, signature)).hex()


def is_session_expired_response(status_code: int, text: str, data: Any) -> bool:
    """Detect HTTP 401/403/404, login HTML redirects, or Huawei CSRF/session error payloads.

    Huawei HarmonyOS/HiLink routers return HTTP 404 with an empty body on
    authenticated API routes (e.g. `/api/system/HostInfo`) once `SessionID_R3`
    expires (~5 minutes).
    """
    if status_code in (401, 403, 404):
        return True
    if isinstance(data, dict):
        err = data.get("err")
        if err not in (None, 0, "0"):
            return True
        err_cat = str(data.get("errorCategory") or "").lower()
        if "csrf" in err_cat or "auth" in err_cat or "session" in err_cat:
            return True
        if "Menu.csrf_err" in str(data):
            return True
    if text:
        lowered = text[:512].lower()
        if "<html" in lowered or "userpassword_ctrl" in lowered or "menu.csrf_err" in lowered:
            return True
    return False


class HuaweiClient:
    """Pure-HTTP SCRAM-SHA256 client for Huawei AX3 Pro / HarmonyOS Mesh+ routers."""

    def __init__(
        self,
        host: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        timeout: Optional[float] = None,
        session: Optional[requests.Session] = None,
    ):
        self.host = (host or os.getenv("HUAWEI_HOST", "")).strip()
        self.user = (user or os.getenv("HUAWEI_USER", "admin")).strip()
        self.password = password if password is not None else os.getenv("HUAWEI_PASSWORD", "")
        self.timeout = float(timeout if timeout is not None else os.getenv("HUAWEI_TIMEOUT", "10"))

        if not self.host:
            raise ValueError("HUAWEI_HOST environment variable is required")
        if not self.password:
            raise ValueError("HUAWEI_PASSWORD environment variable is required")

        if self.host.startswith(("http://", "https://")):
            self.base_url = self.host.rstrip("/")
        else:
            self.base_url = f"http://{self.host}"

        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "huawei-metrics/2.0"})
        self._authenticated = False
        self._preferred_inverted_hmac: Optional[bool] = None
        self._node_clients: Dict[str, "HuaweiClient"] = {}
        self._firmware_check_interval = float(os.getenv("FIRMWARE_CHECK_INTERVAL_SECONDS", "600"))
        self._firmware_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def _fetch_csrf(self) -> Tuple[str, str]:
        for path in ("/html/index.html", "/"):
            resp = self.session.get(f"{self.base_url}{path}", timeout=self.timeout)
            resp.raise_for_status()
            csrf_param, csrf_token = parse_csrf_meta(resp.text)
            if csrf_param and csrf_token:
                return csrf_param, csrf_token
        raise HuaweiAuthError("Could not extract csrf_param/csrf_token from router HTML")

    def _attempt_login(self, inverted_hmac: bool) -> Dict[str, Any]:
        csrf_param, csrf_token = self._fetch_csrf()
        first_nonce = secrets.token_hex(32)

        nonce_resp = self.session.post(
            f"{self.base_url}/api/system/user_login_nonce",
            json={
                "data": {"username": self.user, "firstnonce": first_nonce},
                "csrf": {"csrf_param": csrf_param, "csrf_token": csrf_token},
            },
            timeout=self.timeout,
        )
        nonce_resp.raise_for_status()
        nonce_data = nonce_resp.json()

        if nonce_data.get("err", 0) != 0:
            raise HuaweiAuthError(f"user_login_nonce failed: err={nonce_data.get('err')}")

        salt = nonce_data.get("salt")
        iterations = nonce_data.get("iterations")
        server_nonce = nonce_data.get("servernonce")
        if not salt or not iterations or not server_nonce:
            raise HuaweiAuthError("user_login_nonce response missing SCRAM parameters")

        next_param = nonce_data.get("csrf_param") or nonce_resp.headers.get("csrf_param") or csrf_param
        next_token = nonce_data.get("csrf_token") or nonce_resp.headers.get("csrf_token") or csrf_token

        proof = compute_scram_client_proof(
            password=self.password,
            salt_hex=salt,
            iterations=int(iterations),
            first_nonce=first_nonce,
            server_nonce=server_nonce,
            inverted_hmac=inverted_hmac,
        )

        proof_resp = self.session.post(
            f"{self.base_url}/api/system/user_login_proof",
            json={
                "data": {"clientproof": proof, "finalnonce": server_nonce},
                "csrf": {"csrf_param": next_param, "csrf_token": next_token},
            },
            timeout=self.timeout,
        )
        proof_resp.raise_for_status()
        return proof_resp.json()

    def login(self) -> None:
        """Authenticate against the router using SCRAM-SHA256 without browser/Selenium."""
        self.session.cookies.clear()
        self._authenticated = False

        modes = (
            [self._preferred_inverted_hmac]
            if self._preferred_inverted_hmac is not None
            else [True, False]
        )

        last_err: Optional[str] = None
        for inverted in modes:
            proof_data = self._attempt_login(inverted_hmac=inverted)
            err_code = proof_data.get("err")
            if err_code == 0:
                self._authenticated = True
                self._preferred_inverted_hmac = inverted
                logger.info("Authenticated with Huawei router at %s", self.host)
                return
            last_err = f"err={err_code}, wait_time={proof_data.get('wait_time')}"
            # Stop immediately if the router reports lockout/wait_time to avoid extending lockout
            if proof_data.get("wait_time"):
                break

        raise HuaweiAuthError(f"Huawei login failed ({last_err})")

    def get_json(self, path: str, allow_reauth: bool = True) -> Any:
        """GET a JSON endpoint, automatically renewing the session once on auth/CSRF errors."""
        if not self._authenticated:
            self.login()

        url = f"{self.base_url}{path}"
        resp = self.session.get(url, timeout=self.timeout)

        data: Any = None
        parse_error: Optional[Exception] = None
        try:
            data = resp.json()
        except ValueError as exc:
            parse_error = exc

        if is_session_expired_response(resp.status_code, resp.text, data):
            if allow_reauth:
                logger.info("Session/CSRF expired on %s (HTTP %s); re-authenticating", path, resp.status_code)
                self.login()
                return self.get_json(path, allow_reauth=False)
            self._authenticated = False
            raise HuaweiAuthError(f"Authentication failed on {path} after session renewal (HTTP {resp.status_code})")

        try:
            resp.raise_for_status()
        except Exception:
            self._authenticated = False
            raise
        if parse_error is not None:
            raise HuaweiClientError(f"Invalid JSON from {path}: {parse_error}") from parse_error

        return data

    def get_optional_json(self, path: str, default: Any) -> Any:
        """GET an optional endpoint without failing the whole scrape if unsupported."""
        try:
            return self.get_json(path)
        except Exception as exc:
            logger.warning("Optional endpoint %s unavailable: %s", path, exc)
            return default

    @staticmethod
    def _normalize_base_url(raw_url: Any) -> str:
        text = str(raw_url or "").strip().rstrip("/")
        if not text:
            return ""
        if text.startswith(("http://", "https://")):
            return text
        return f"http://{text}"

    def _get_node_client(self, node_url: str) -> "HuaweiClient":
        client = self._node_clients.get(node_url)
        if client is None:
            client = HuaweiClient(
                host=node_url,
                user=self.user,
                password=self.password,
                timeout=self.timeout,
            )
            self._node_clients[node_url] = client
        return client

    @staticmethod
    def _sanitize_deviceinfo(raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            return {}
        return {
            k: v
            for k, v in raw.items()
            if k not in ("csrf_param", "csrf_token", "SerialNumber", "uuid")
        }

    @staticmethod
    def _sanitize_wifi_radio(raw: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, dict) or not raw:
            return None
        return {
            "band": str(raw.get("X_OperatingFrequencyBand") or "").strip(),
            "enable": raw.get("Enable"),
            "channel": raw.get("Channel"),
            "bandwidth": str(raw.get("Bandwidth") or raw.get("X_Wlan11NBWControl") or "").strip(),
            "tx_power": raw.get("TransmitPower"),
            "standard": str(raw.get("X_WlanStandard") or "").strip(),
            "ap_nums": raw.get("ApNums"),
        }

    def _collect_cached_online_state(
        self,
        client: "HuaweiClient",
        cache_key: str,
        now_mono: Optional[float] = None,
    ) -> Dict[str, Any]:
        now = time.monotonic() if now_mono is None else now_mono
        cached = self._firmware_cache.get(cache_key)
        if cached is not None and (now - cached[0]) < self._firmware_check_interval:
            return cached[1]
        raw = client.get_optional_json("/api/system/onlinestate", None)
        if isinstance(raw, dict):
            sanitized = {
                "current_version": str(raw.get("CurrentVersion") or "").strip(),
                "latest_version": str(raw.get("Version") or "").strip(),
                "update_state": raw.get("UpdateState"),
            }
            self._firmware_cache[cache_key] = (now, sanitized)
            return sanitized
        return cached[1] if cached is not None else {}

    def _collect_single_node_telemetry(
        self,
        client: "HuaweiClient",
        device_name: str,
        mac: str,
        is_main: bool,
        cache_key: str,
        primary_deviceinfo: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        procs = client.get_optional_json("/api/system/processstatus", None)
        node_devinfo = (
            self._sanitize_deviceinfo(primary_deviceinfo)
            if (is_main and isinstance(primary_deviceinfo, dict))
            else self._sanitize_deviceinfo(client.get_optional_json("/api/system/deviceinfo", None))
        )

        eth_raw = client.get_optional_json("/api/ntwk/ethnegotiation", None)
        eth_ports: List[Dict[str, Any]] = []
        if isinstance(eth_raw, dict) and isinstance(eth_raw.get("ethintflist"), list):
            eth_ports = [p for p in eth_raw["ethintflist"] if isinstance(p, dict)]

        wifi_radios: List[Dict[str, Any]] = []
        for radio_type in (1, 2):
            radio_raw = client.get_optional_json(f"/api/system/diagnose_wlan_basic?type={radio_type}", None)
            radio = self._sanitize_wifi_radio(radio_raw)
            if radio is not None:
                wifi_radios.append(radio)

        online_state = self._collect_cached_online_state(client, cache_key)

        has_any = bool(
            (isinstance(procs, list) and procs)
            or node_devinfo
            or eth_ports
            or wifi_radios
            or online_state
        )
        if not has_any:
            return None

        return {
            "device_name": device_name,
            "mac": mac,
            "is_main": is_main,
            "processes": procs if isinstance(procs, list) else [],
            "deviceinfo": node_devinfo,
            "eth_ports": eth_ports,
            "wifi_radios": wifi_radios,
            "online_state": online_state,
        }

    def collect_mesh_node_telemetry(self, deviceinfo: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Discover all Mesh nodes via /api/system/diagnose_crash_devlist and collect per-node telemetry.

        Collects CPU/memory (processstatus), uptime/firmware (deviceinfo), Ethernet ports
        (ethnegotiation), Wi-Fi radios (diagnose_wlan_basic), and cached firmware update status
        (onlinestate) with per-node SCRAM-SHA256 session caching and isolated failure handling.
        """
        info = deviceinfo if isinstance(deviceinfo, dict) else {}
        primary_name = (
            str(info.get("FriendlyName") or "").strip()
            or str(info.get("DeviceName") or "").strip()
            or "primary"
        )

        devlist = self.get_optional_json("/api/system/diagnose_crash_devlist", None)
        results: List[Dict[str, Any]] = []
        active_sat_urls = set()

        if isinstance(devlist, list) and devlist:
            for entry in devlist:
                if not isinstance(entry, dict):
                    continue
                node_url = self._normalize_base_url(entry.get("URL"))
                is_main = bool(entry.get("IsMainDevice")) or (bool(node_url) and node_url == self.base_url)
                mac = str(entry.get("MACAddress") or "").strip().upper()
                device_name = (
                    str(entry.get("DeviceName") or "").strip()
                    or (primary_name if is_main else (mac or "satellite"))
                )

                if is_main:
                    node_data = self._collect_single_node_telemetry(
                        client=self,
                        device_name=device_name,
                        mac=mac,
                        is_main=True,
                        cache_key=self.base_url,
                        primary_deviceinfo=info,
                    )
                else:
                    if not node_url:
                        continue
                    active_sat_urls.add(node_url)
                    try:
                        sat_client = self._get_node_client(node_url)
                        node_data = self._collect_single_node_telemetry(
                            client=sat_client,
                            device_name=device_name,
                            mac=mac,
                            is_main=False,
                            cache_key=node_url,
                        )
                    except Exception as exc:
                        logger.warning("Failed to collect telemetry from Mesh node %s: %s", device_name, exc)
                        node_data = None

                if node_data is not None:
                    results.append(node_data)

            stale_urls = [u for u in self._node_clients if u not in active_sat_urls]
            for stale_url in stale_urls:
                del self._node_clients[stale_url]
                self._firmware_cache.pop(stale_url, None)

        if not results:
            fallback = self._collect_single_node_telemetry(
                client=self,
                device_name=primary_name,
                mac="",
                is_main=True,
                cache_key=self.base_url,
                primary_deviceinfo=info,
            )
            if fallback is not None:
                results.append(fallback)

        return results

    def collect_process_status(self, deviceinfo: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Backward-compatible wrapper returning nodes with non-empty /api/system/processstatus lists."""
        return [
            {
                "device_name": n["device_name"],
                "mac": n["mac"],
                "is_main": n["is_main"],
                "processes": n["processes"],
            }
            for n in self.collect_mesh_node_telemetry(deviceinfo=deviceinfo)
            if n.get("processes")
        ]

    def collect_all(self) -> Dict[str, Any]:
        """Collect all router and HarmonyOS Mesh+ endpoints in a single consistent round."""
        hosts = self.get_json("/api/system/HostInfo")
        if not isinstance(hosts, list):
            raise HuaweiClientError(f"Expected list from /api/system/HostInfo, got {type(hosts).__name__}")

        wan = self.get_json("/api/ntwk/wan?type=active")
        if not isinstance(wan, dict):
            raise HuaweiClientError(f"Expected dict from /api/ntwk/wan?type=active, got {type(wan).__name__}")

        topology = self.get_optional_json("/api/device/topology", [])
        if not isinstance(topology, list):
            topology = []

        wandetect = self.get_optional_json("/api/ntwk/wandetect", {})
        if not isinstance(wandetect, dict):
            wandetect = {}

        deviceinfo_raw = self.get_optional_json("/api/system/deviceinfo", {})
        deviceinfo = self._sanitize_deviceinfo(deviceinfo_raw)

        node_telemetry = self.collect_mesh_node_telemetry(deviceinfo=deviceinfo)
        process_status = [
            {
                "device_name": n["device_name"],
                "mac": n["mac"],
                "is_main": n["is_main"],
                "processes": n["processes"],
            }
            for n in node_telemetry
            if n.get("processes")
        ]

        return {
            "hosts": hosts,
            "wan": wan,
            "topology": topology,
            "wandetect": wandetect,
            "deviceinfo": deviceinfo,
            "process_status": process_status,
            "node_telemetry": node_telemetry,
        }

    def collect_fast_rates(self) -> Dict[str, Any]:
        """Lightweight poll fetching only HostInfo and active WAN for sub-interval rate integration."""
        hosts = self.get_json("/api/system/HostInfo")
        if not isinstance(hosts, list):
            raise HuaweiClientError(f"Expected list from /api/system/HostInfo, got {type(hosts).__name__}")

        wan = self.get_optional_json("/api/ntwk/wan?type=active", {})
        if not isinstance(wan, dict):
            wan = {}

        return {"hosts": hosts, "wan": wan}


# Backward-compatible alias
Ax3Pro = HuaweiClient
