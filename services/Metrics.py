import datetime
import json
import logging
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)
_ASCII_SUBSYSTEM_RE = re.compile(r"[^a-z0-9_-]+")


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
        if math.isnan(parsed) or math.isinf(parsed):
            return default
        return parsed
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _escape_prom_label(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_labels(labels: Dict[str, Any]) -> str:
    if not labels:
        return ""
    parts = [f'{k}="{_escape_prom_label(v)}"' for k, v in labels.items()]
    return "{" + ", ".join(parts) + "}"


def extract_rssi(host_item: Dict[str, Any]) -> Tuple[Optional[int], Optional[int]]:
    """Extract (rssi_dbm, signal_quality) for a Wi-Fi client.

    On Huawei HarmonyOS Mesh+, clients on the primary router report negative
    `staRssi` (dBm) and positive `rssi` (0-100 quality). Clients on satellite
    nodes often report `staRssi == 0` while `rssi` still reflects signal
    quality (~ dBm + 100). LAN devices report 0 for both and return (None, None).
    """
    interface = str(host_item.get("InterfaceType") or "").strip()
    if not interface or interface.upper() in ("LAN", "ETHERNET", "WAN"):
        return None, None

    sta_rssi = _safe_int(host_item.get("staRssi"))
    signal_quality = _safe_int(host_item.get("rssi"))

    quality_out = signal_quality if (signal_quality is not None and signal_quality > 0) else None

    if sta_rssi is not None and sta_rssi < 0:
        rssi_dbm: Optional[int] = sta_rssi
    elif quality_out is not None:
        rssi_dbm = quality_out - 100
    else:
        rssi_dbm = None

    return rssi_dbm, quality_out


def resolve_host_name(host_item: Dict[str, Any]) -> Tuple[str, str]:
    """Return (display_name, normalized_device_key) for a HostInfo record."""
    actual_name = str(host_item.get("ActualName") or "").strip()
    host_name = str(host_item.get("HostName") or "").strip()
    name = actual_name or host_name

    mac = str(host_item.get("MACAddress") or "").strip().upper()
    raw_id = str(host_item.get("ID") or mac or "no_id").strip()
    device_key = raw_id.replace("-", "_").replace(".", "_").replace(":", "_")

    if not name:
        name = f"Unknown_{device_key}"
    return name, device_key


def parse_mesh_topology(
    topology_data: List[Dict[str, Any]],
    hosts_data: List[Dict[str, Any]],
    primary_name: str = "primary",
) -> Tuple[Dict[str, str], List[Dict[str, Any]]]:
    """Parse `/api/device/topology` + `/api/system/HostInfo` into Mesh node metadata.

    Returns:
        mac_to_node: mapping of uppercase client MAC -> mesh node display name
        mesh_nodes: list of structured node dicts (primary + all satellites)
    """
    hosts_by_mac: Dict[str, Dict[str, Any]] = {}
    for item in hosts_data or []:
        mac = str(item.get("MACAddress") or "").strip().upper()
        if mac:
            hosts_by_mac[mac] = item

    primary_mac = ""
    for entry in topology_data or []:
        if "routerSelf" in entry:
            primary_mac = str(entry.get("MACAddress") or "").strip().upper()
            break

    mac_to_node: Dict[str, str] = {}
    nodes_by_name: Dict[str, Dict[str, Any]] = {
        primary_name: {
            "name": primary_name,
            "role": "primary",
            "mac": primary_mac,
            "online": True,
            "backhaul_interface": "WAN",
            "backhaul_rssi_dbm": None,
            "active_clients": 0,
            "clients": [],
        }
    }
    seen_satellite_macs = set()

    def _walk(entries: List[Dict[str, Any]], parent_node: str) -> None:
        for entry in entries or []:
            if "routerSelf" in entry:
                continue
            mac = str(entry.get("MACAddress") or "").strip().upper()
            if not mac:
                continue

            host_info = hosts_by_mac.get(mac, {})
            children = entry.get("ConnectedDevices") or []
            is_satellite = (
                str(entry.get("HiLinkType") or "") == "Device"
                or bool(host_info.get("IsSlave"))
                or bool(children)
            )

            if is_satellite:
                sat_name = (
                    str(host_info.get("ActualName") or "").strip()
                    or str(host_info.get("HostName") or "").strip()
                    or mac
                )
                sat_online = bool(entry.get("Active")) if entry.get("Active") is not None else bool(host_info.get("Active"))
                rssi_dbm, _ = extract_rssi(host_info)
                seen_satellite_macs.add(mac)
                mac_to_node[mac] = parent_node

                nodes_by_name[sat_name] = {
                    "name": sat_name,
                    "role": "satellite",
                    "mac": mac,
                    "parent_node": parent_node,
                    "online": sat_online,
                    "backhaul_interface": str(host_info.get("InterfaceType") or "unknown"),
                    "backhaul_rssi_dbm": rssi_dbm,
                    "active_clients": 0,
                    "clients": [],
                }
                _walk(children, sat_name)
            else:
                mac_to_node[mac] = parent_node

    _walk(topology_data or [], primary_name)

    # Also include offline satellites present in HostInfo (IsSlave=True) even if absent from topology
    for mac, host_info in hosts_by_mac.items():
        if bool(host_info.get("IsSlave")) and mac not in seen_satellite_macs:
            sat_name = (
                str(host_info.get("ActualName") or "").strip()
                or str(host_info.get("HostName") or "").strip()
                or mac
            )
            rssi_dbm, _ = extract_rssi(host_info)
            nodes_by_name[sat_name] = {
                "name": sat_name,
                "role": "satellite",
                "mac": mac,
                "parent_node": primary_name,
                "online": bool(host_info.get("Active")),
                "backhaul_interface": str(host_info.get("InterfaceType") or "unknown"),
                "backhaul_rssi_dbm": rssi_dbm,
                "active_clients": 0,
                "clients": [],
            }

    # Populate active clients per node
    for item in hosts_data or []:
        if item.get("Active") is not True:
            continue
        if bool(item.get("IsSlave")):
            continue
        mac = str(item.get("MACAddress") or "").strip().upper()
        node_name = mac_to_node.get(mac, primary_name)
        if node_name not in nodes_by_name:
            node_name = primary_name
        host_name, _ = resolve_host_name(item)
        rssi_dbm, signal_quality = extract_rssi(item)
        nodes_by_name[node_name]["active_clients"] += 1
        nodes_by_name[node_name]["clients"].append(
            {
                "host": host_name,
                "mac": mac,
                "ip": str(item.get("IPAddress") or ""),
                "interface": str(item.get("InterfaceType") or "unknown"),
                "rssi_dbm": rssi_dbm,
                "signal_quality": signal_quality,
                "is_guest": bool(item.get("IsGuest")),
            }
        )

    return mac_to_node, list(nodes_by_name.values())


def _normalize_subsystem(item: Dict[str, Any]) -> str:
    """Extract a safe ASCII subsystem label from a `/api/system/processstatus` entry.

    Uses `Icon` (ASCII identifier) instead of `Name` (localized Chinese text on
    HarmonyOS routers), mapping empty `Icon` / `Total` entries to `"total"`.
    """
    icon = str(item.get("Icon") or "").strip().lower()
    name = str(item.get("Name") or "").strip().lower()
    if not icon or name == "total":
        return "total"
    cleaned = _ASCII_SUBSYSTEM_RE.sub("_", icon).strip("_")
    return cleaned or "unknown"


def _clamp_percent(value: Any) -> Optional[float]:
    parsed = _safe_float(value, default=math.nan)
    if math.isnan(parsed):
        return None
    return max(0.0, min(100.0, parsed))


def parse_process_status(
    nodes_raw: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse multi-node `/api/system/processstatus` payloads into Prometheus records and summaries."""
    prom_records: List[Dict[str, Any]] = []
    node_summaries: List[Dict[str, Any]] = []

    for node in nodes_raw or []:
        if not isinstance(node, dict):
            continue
        procs = node.get("processes")
        if not isinstance(procs, list) or not procs:
            continue

        is_main = bool(node.get("is_main"))
        role = "primary" if is_main else "satellite"
        mac = str(node.get("mac") or "").strip().upper()
        mesh_node = str(node.get("device_name") or "").strip() or mac or role

        seen_subsystems = set()
        total_cpu: Optional[float] = None
        total_mem: Optional[float] = None
        subsystems_map: Dict[str, Dict[str, float]] = {}

        for item in procs:
            if not isinstance(item, dict):
                continue
            subsystem = _normalize_subsystem(item)
            if subsystem in seen_subsystems:
                continue
            cpu = _clamp_percent(item.get("CpuUsage"))
            mem = _clamp_percent(item.get("MemUsage"))
            if cpu is None and mem is None:
                continue

            seen_subsystems.add(subsystem)
            cpu_val = cpu if cpu is not None else 0.0
            mem_val = mem if mem is not None else 0.0

            prom_records.append(
                {
                    "mesh_node": mesh_node,
                    "role": role,
                    "is_main": "true" if is_main else "false",
                    "mac": mac,
                    "subsystem": subsystem,
                    "cpu_percent": cpu_val,
                    "memory_percent": mem_val,
                }
            )

            if subsystem == "total":
                total_cpu = cpu_val
                total_mem = mem_val
            else:
                subsystems_map[subsystem] = {
                    "cpu_percent": cpu_val,
                    "memory_percent": mem_val,
                }

        if total_cpu is not None or total_mem is not None:
            node_summaries.append(
                {
                    "mesh_node": mesh_node,
                    "role": role,
                    "is_main": is_main,
                    "mac": mac,
                    "cpu_percent": total_cpu if total_cpu is not None else 0.0,
                    "memory_percent": total_mem if total_mem is not None else 0.0,
                    "subsystems": subsystems_map,
                }
            )

    return prom_records, node_summaries


def _parse_bandwidth_mhz(raw_bw: Any) -> Optional[int]:
    """Extract maximum channel width in MHz from strings like '20', '20/40/80', or '160MHz'."""
    nums = [int(m) for m in re.findall(r"\d+", str(raw_bw or ""))]
    return max(nums) if nums else None


def parse_node_telemetry(nodes_raw: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Parse multi-node Ethernet ports, Wi-Fi radios, per-node uptime, and firmware status."""
    eth_ports: List[Dict[str, Any]] = []
    wifi_radios: List[Dict[str, Any]] = []
    node_uptimes: List[Dict[str, Any]] = []
    firmware_states: List[Dict[str, Any]] = []
    per_node_extra: Dict[str, Dict[str, Any]] = {}

    for node in nodes_raw or []:
        if not isinstance(node, dict):
            continue
        is_main = bool(node.get("is_main"))
        role = "primary" if is_main else "satellite"
        mac = str(node.get("mac") or "").strip().upper()
        mesh_node = str(node.get("device_name") or "").strip() or mac or role

        extra = per_node_extra.setdefault(
            mesh_node,
            {
                "mesh_node": mesh_node,
                "role": role,
                "is_main": is_main,
                "mac": mac,
                "uptime_seconds": None,
                "firmware": "",
                "eth_ports": [],
                "wifi_radios": [],
                "firmware_update_available": None,
            },
        )

        # 1. Per-node uptime & firmware
        devinfo = node.get("deviceinfo") if isinstance(node.get("deviceinfo"), dict) else {}
        uptime_val = _safe_int(devinfo.get("UpTime"))
        model = str(devinfo.get("FriendlyName") or devinfo.get("DeviceName") or mesh_node).strip()
        firmware = str(devinfo.get("SoftwareVersion") or "").strip()
        if uptime_val is not None:
            extra["uptime_seconds"] = uptime_val
            extra["firmware"] = firmware
            node_uptimes.append(
                {
                    "mesh_node": mesh_node,
                    "role": role,
                    "model": model,
                    "firmware": firmware or "unknown",
                    "uptime_seconds": uptime_val,
                }
            )

        # 2. Ethernet physical ports
        seen_ports = set()
        for port in node.get("eth_ports") or []:
            if not isinstance(port, dict):
                continue
            port_name = str(port.get("PortName") or "").strip()
            if not port_name or port_name in seen_ports:
                continue
            seen_ports.add(port_name)
            status = 1 if _safe_int(port.get("Status"), 0) else 0
            speed = max(0, _safe_int(port.get("Speed"), 0) or 0)
            rec = {
                "mesh_node": mesh_node,
                "role": role,
                "port": port_name,
                "status": status,
                "speed_mbps": speed,
            }
            eth_ports.append(rec)
            extra["eth_ports"].append({"port": port_name, "status": status, "speed_mbps": speed})

        # 3. Wi-Fi radios (2.4GHz / 5GHz)
        seen_bands = set()
        for radio in node.get("wifi_radios") or []:
            if not isinstance(radio, dict):
                continue
            band = str(radio.get("band") or "").strip()
            if not band or band in seen_bands:
                continue
            seen_bands.add(band)
            enabled = 1 if _safe_int(radio.get("enable"), 0) else 0
            channel = _safe_int(radio.get("channel"))
            bw_str = str(radio.get("bandwidth") or "").strip()
            bw_mhz = _parse_bandwidth_mhz(bw_str)
            tx_power = _clamp_percent(radio.get("tx_power"))
            rec = {
                "mesh_node": mesh_node,
                "role": role,
                "band": band,
                "enabled": enabled,
                "channel": channel,
                "bandwidth": bw_str or "unknown",
                "bandwidth_mhz": bw_mhz,
                "tx_power_percent": tx_power,
            }
            wifi_radios.append(rec)
            extra["wifi_radios"].append(
                {
                    "band": band,
                    "enabled": enabled,
                    "channel": channel,
                    "bandwidth": bw_str,
                    "bandwidth_mhz": bw_mhz,
                    "tx_power_percent": tx_power,
                }
            )

        # 4. Firmware update availability
        online_state = node.get("online_state") if isinstance(node.get("online_state"), dict) else {}
        cur_ver = str(online_state.get("current_version") or firmware or "").strip()
        latest_ver = str(online_state.get("latest_version") or "").strip()
        if cur_ver and latest_ver:
            update_avail = 1 if latest_ver != cur_ver else 0
            extra["firmware_update_available"] = update_avail
            firmware_states.append(
                {
                    "mesh_node": mesh_node,
                    "role": role,
                    "current_version": cur_ver,
                    "latest_version": latest_ver,
                    "update_available": update_avail,
                }
            )

    return {
        "eth_ports": eth_ports,
        "wifi_radios": wifi_radios,
        "node_uptimes": node_uptimes,
        "firmware_states": firmware_states,
        "per_node_extra": per_node_extra,
    }


class MetricsCollector:
    """Stateful, counter-reset-safe metrics processor for Prometheus and ClickHouse."""

    def __init__(
        self,
        metric_name: str = "network_traffic",
        idle_timeout_seconds: Optional[float] = None,
        max_valid_rate_mbps: Optional[float] = None,
    ):
        self.metric_name = metric_name
        self.idle_timeout_seconds = float(
            idle_timeout_seconds
            if idle_timeout_seconds is not None
            else os.getenv("RATE_IDLE_TIMEOUT_SECONDS", "65")
        )
        max_mbps = float(
            max_valid_rate_mbps
            if max_valid_rate_mbps is not None
            else os.getenv("MAX_VALID_RATE_MBPS", "1000")
        )
        # Convert Mbps physical ceiling to KB/s (1 Mbps = 125 KB/s); <= 0 disables sanity cap
        self._max_valid_rate_kbs: float = (max_mbps * 125.0) if max_mbps > 0 else 0.0
        # Previous readings per (device_key, direction) -> (last_val_kb, last_ts_seconds, last_rate_kbs)
        self._prev_state: Dict[Tuple[str, str], Tuple[float, float, float]] = {}
        # Dedicated monotonic state for Mesh satellite clients (integrated from live UpRate/DownRate KB/s)
        # _sat_offset_kb adds monotonically onto router TxKBytes/RxKBytes so roaming primary <-> satellite
        # keeps a single continuous counter in Prometheus without resets or 2x duplication.
        self._sat_offset_kb: Dict[Tuple[str, str], float] = {}
        self._sat_last_ts: Dict[Tuple[str, str], float] = {}
        self._sat_pending_kb: Dict[Tuple[str, str], float] = {}
        self._sat_pending_dt: Dict[Tuple[str, str], float] = {}
        self._sat_active_last_tick: set = set()
        # Sub-interval integration state for WAN (UpBandwidth/DownBandwidth KB/s)
        self._wan_total_kb: Dict[Tuple[str, str], float] = {}
        self._wan_last_ts: Dict[Tuple[str, str], float] = {}
        self._wan_pending_kb: Dict[Tuple[str, str], float] = {}
        self._wan_pending_dt: Dict[Tuple[str, str], float] = {}
        # Uniform per-client WAN traffic state (UpRate/DownRate KB/s for ALL active non-slave clients)
        self._cwan_total_kb: Dict[Tuple[str, str], float] = {}
        self._cwan_last_ts: Dict[Tuple[str, str], float] = {}
        self._cwan_pending_kb: Dict[Tuple[str, str], float] = {}
        self._cwan_pending_dt: Dict[Tuple[str, str], float] = {}
        self._cwan_active_last_tick: set = set()
        # Cached topology mapping for lightweight sub-interval rate polls
        self._last_mac_to_node: Dict[str, str] = {}
        self._last_primary_name: str = "primary"
        self._max_rate_delta_seconds: float = max(self.idle_timeout_seconds, 120.0)

    def _compute_lan_counter(
        self,
        device_key: str,
        direction: str,
        current_kb: float,
        now_ts: float,
    ) -> Tuple[float, float, float]:
        """Compute (rate_kbs, interval_kb, total_kb) with counter-reset and 30s-flush smoothing.

        Huawei AX3 Pro firmware flushes cumulative TxKBytes/RxKBytes roughly every ~30s.
        On intermediate ticks where `value == prev_val`, we keep `prev_ts` anchored to the
        last real update and hold `prev_rate` until `idle_timeout_seconds` elapses, avoiding
        sawtooth drops to 0 and 2x/3x artificial spikes while emitting `interval_kb = 0.0`
        so cumulative byte totals are never double-counted.
        """
        value = max(0.0, current_kb)
        key = (device_key, direction)
        prev = self._prev_state.get(key)

        if prev is None:
            self._prev_state[key] = (value, now_ts, 0.0)
            return 0.0, 0.0, value

        prev_val, prev_ts, prev_rate = prev
        if value < prev_val:
            # Counter reset (router reboot or client reconnect): never emit negative delta/rate
            self._prev_state[key] = (value, now_ts, 0.0)
            self._sat_offset_kb.pop(key, None)
            return 0.0, 0.0, value

        if value == prev_val:
            elapsed = max(0.0, now_ts - prev_ts)
            if elapsed <= self.idle_timeout_seconds:
                # Hold last known real rate while waiting for the router's ~30s counter flush
                return prev_rate, 0.0, value
            # Truly idle beyond timeout: drop rate to 0 and advance anchor so future bursts aren't diluted
            self._prev_state[key] = (value, now_ts, 0.0)
            return 0.0, 0.0, value

        delta_time = now_ts - prev_ts
        interval_kb = value - prev_val
        rate_kbs = (interval_kb / delta_time) if delta_time > 0 else 0.0
        self._prev_state[key] = (value, now_ts, rate_kbs)
        return rate_kbs, interval_kb, value

    def _sanitize_instant_rate_kbs(self, rate_kbs: float, source: str, device_key: str, direction: str) -> float:
        """Discard physically impossible instant rates caused by Huawei firmware uint32 counter wraparound."""
        rate = max(0.0, rate_kbs)
        if self._max_valid_rate_kbs > 0 and rate > self._max_valid_rate_kbs:
            logger.warning(
                "Ignoring implausible %s %s rate for %s: %.1f KB/s (%.1f Mbps > ceiling %.1f Mbps; likely firmware uint32 wraparound)",
                source,
                direction,
                device_key,
                rate,
                (rate * 8.0) / 1000.0,
                (self._max_valid_rate_kbs * 8.0) / 1000.0,
            )
            return 0.0
        return rate

    def _integrate_wan_tick(
        self,
        device_key: str,
        direction: str,
        bandwidth_kbs: float,
        now_ts: float,
    ) -> float:
        """Integrate a single WAN UpBandwidth/DownBandwidth (KB/s) observation into pending window."""
        rate = self._sanitize_instant_rate_kbs(bandwidth_kbs, "WAN", device_key, direction)
        key = (device_key, direction)
        prev_ts = self._wan_last_ts.get(key)
        if prev_ts is None:
            self._wan_total_kb.setdefault(key, 0.0)
            self._wan_last_ts[key] = now_ts
            return rate

        delta_time = max(0.0, now_ts - prev_ts)
        if delta_time > self._max_rate_delta_seconds:
            delta_time = 0.0

        step_kb = rate * delta_time
        self._wan_pending_kb[key] = self._wan_pending_kb.get(key, 0.0) + step_kb
        self._wan_pending_dt[key] = self._wan_pending_dt.get(key, 0.0) + delta_time
        self._wan_total_kb[key] = self._wan_total_kb.get(key, 0.0) + step_kb
        self._wan_last_ts[key] = now_ts
        return rate

    def _compute_wan_bandwidth(
        self,
        device_key: str,
        direction: str,
        bandwidth_kbs: float,
        now_ts: float,
    ) -> Tuple[float, float, float]:
        """Compute (rate_kbs, interval_kb, total_kb) for WAN instant bandwidth, draining any sub-polls."""
        rate = self._integrate_wan_tick(device_key, direction, bandwidth_kbs, now_ts)
        key = (device_key, direction)
        interval_kb = self._wan_pending_kb.pop(key, 0.0)
        window_dt = self._wan_pending_dt.pop(key, 0.0)
        avg_rate = (interval_kb / window_dt) if window_dt > 0 else rate
        total_kb = self._wan_total_kb.get(key, 0.0)
        return avg_rate, interval_kb, total_kb

    def _integrate_satellite_tick(
        self,
        device_key: str,
        direction: str,
        rate_kbs: float,
        now_ts: float,
    ) -> float:
        """Integrate a single Mesh satellite UpRate/DownRate (KB/s) observation into pending window."""
        rate = self._sanitize_instant_rate_kbs(rate_kbs, "satellite", device_key, direction)
        key = (device_key, direction)
        prev_ts = self._sat_last_ts.get(key)

        if prev_ts is None or key not in self._sat_active_last_tick:
            # First observation or returned to satellite after disconnecting/roaming to primary:
            # anchor timestamp without multiplying by offline gap.
            self._sat_offset_kb.setdefault(key, 0.0)
            self._sat_last_ts[key] = now_ts
            return rate

        delta_time = max(0.0, now_ts - prev_ts)
        if delta_time > self._max_rate_delta_seconds:
            delta_time = 0.0

        step_kb = rate * delta_time
        self._sat_pending_kb[key] = self._sat_pending_kb.get(key, 0.0) + step_kb
        self._sat_pending_dt[key] = self._sat_pending_dt.get(key, 0.0) + delta_time
        self._sat_offset_kb[key] = self._sat_offset_kb.get(key, 0.0) + step_kb
        self._sat_last_ts[key] = now_ts
        return rate

    def _compute_satellite_rate(
        self,
        device_key: str,
        direction: str,
        rate_kbs: float,
        raw_kb: float,
        now_ts: float,
    ) -> Tuple[float, float, float]:
        """Compute (rate_kbs, interval_kb, total_kb) for a Mesh satellite client, draining sub-polls.

        `total_kb` adds the monotonic satellite accumulator onto the router's frozen `TxKBytes`/`RxKBytes`
        base so the device maintains one continuous counter across primary <-> satellite roaming.
        """
        rate = self._integrate_satellite_tick(device_key, direction, rate_kbs, now_ts)
        key = (device_key, direction)
        interval_kb = self._sat_pending_kb.pop(key, 0.0)
        window_dt = self._sat_pending_dt.pop(key, 0.0)
        avg_rate = (interval_kb / window_dt) if window_dt > 0 else rate
        total_kb = max(0.0, raw_kb) + self._sat_offset_kb.get(key, 0.0)
        return avg_rate, interval_kb, total_kb

    def _integrate_client_wan_tick(
        self,
        device_key: str,
        direction: str,
        rate_kbs: float,
        now_ts: float,
    ) -> float:
        """Integrate a single per-client WAN UpRate/DownRate (KB/s) observation (all Mesh nodes)."""
        rate = self._sanitize_instant_rate_kbs(rate_kbs, "client-WAN", device_key, direction)
        key = (device_key, direction)
        prev_ts = self._cwan_last_ts.get(key)

        if prev_ts is None or key not in self._cwan_active_last_tick:
            self._cwan_total_kb.setdefault(key, 0.0)
            self._cwan_last_ts[key] = now_ts
            return rate

        delta_time = max(0.0, now_ts - prev_ts)
        if delta_time > self._max_rate_delta_seconds:
            delta_time = 0.0

        step_kb = rate * delta_time
        self._cwan_pending_kb[key] = self._cwan_pending_kb.get(key, 0.0) + step_kb
        self._cwan_pending_dt[key] = self._cwan_pending_dt.get(key, 0.0) + delta_time
        self._cwan_total_kb[key] = self._cwan_total_kb.get(key, 0.0) + step_kb
        self._cwan_last_ts[key] = now_ts
        return rate

    def _compute_client_wan_rate(
        self,
        device_key: str,
        direction: str,
        rate_kbs: float,
        now_ts: float,
    ) -> Tuple[float, float, float]:
        """Compute (rate_kbs, interval_kb, total_kb) for uniform per-client WAN traffic (no LAN-to-LAN)."""
        rate = self._integrate_client_wan_tick(device_key, direction, rate_kbs, now_ts)
        key = (device_key, direction)
        interval_kb = self._cwan_pending_kb.pop(key, 0.0)
        window_dt = self._cwan_pending_dt.pop(key, 0.0)
        avg_rate = (interval_kb / window_dt) if window_dt > 0 else rate
        total_kb = self._cwan_total_kb.get(key, 0.0)
        return avg_rate, interval_kb, total_kb

    def accumulate_rate_sample(
        self,
        hosts: List[Dict[str, Any]],
        wan: Optional[Dict[str, Any]] = None,
        now_ts: Optional[float] = None,
    ) -> None:
        """Integrate a lightweight sub-interval rate sample (all clients WAN + satellite + global WAN)."""
        ts = float(now_ts if now_ts is not None else time.time())
        active_sat_keys = set()
        active_cwan_keys = set()

        for item in hosts or []:
            if item.get("Active") is not True or bool(item.get("IsSlave")):
                continue
            _, device_key = resolve_host_name(item)
            up_kbs = _safe_float(item.get("UpRate"), 0.0)
            down_kbs = _safe_float(item.get("DownRate"), 0.0)

            self._integrate_client_wan_tick(device_key, "tx", up_kbs, ts)
            self._integrate_client_wan_tick(device_key, "rx", down_kbs, ts)
            active_cwan_keys.add((device_key, "tx"))
            active_cwan_keys.add((device_key, "rx"))

            if self._last_mac_to_node:
                mac = str(item.get("MACAddress") or "").strip().upper()
                mesh_node = self._last_mac_to_node.get(mac, self._last_primary_name)
                if mesh_node != self._last_primary_name:
                    self._integrate_satellite_tick(device_key, "tx", up_kbs, ts)
                    self._integrate_satellite_tick(device_key, "rx", down_kbs, ts)
                    active_sat_keys.add((device_key, "tx"))
                    active_sat_keys.add((device_key, "rx"))

        self._cwan_active_last_tick = active_cwan_keys
        if self._last_mac_to_node:
            self._sat_active_last_tick = active_sat_keys

        if isinstance(wan, dict) and wan:
            self._integrate_wan_tick("wan_port_internet", "tx", _safe_float(wan.get("UpBandwidth"), 0.0), ts)
            self._integrate_wan_tick("wan_port_internet", "rx", _safe_float(wan.get("DownBandwidth"), 0.0), ts)

    def process_scrape(
        self,
        raw_data: Dict[str, Any],
        scrape_duration: float = 0.0,
        now_ts: Optional[float] = None,
        now_dt: Optional[datetime.datetime] = None,
    ) -> Dict[str, Any]:
        """Process a full router scrape into Prometheus text, ClickHouse rows, JSON and Mesh topology."""
        ts = float(now_ts if now_ts is not None else time.time())
        dt = now_dt if now_dt is not None else datetime.datetime.now(datetime.timezone.utc)

        hosts = raw_data.get("hosts") or []
        wan = raw_data.get("wan") or {}
        topology = raw_data.get("topology") or []
        wandetect = raw_data.get("wandetect") or {}
        deviceinfo = raw_data.get("deviceinfo") or {}

        primary_name = (
            str(deviceinfo.get("FriendlyName") or "").strip()
            or str(deviceinfo.get("DeviceName") or "").strip()
            or "primary"
        )

        mac_to_node, mesh_nodes = parse_mesh_topology(topology, hosts, primary_name=primary_name)
        self._last_mac_to_node = mac_to_node
        self._last_primary_name = primary_name
        node_telemetry_raw = raw_data.get("node_telemetry") or raw_data.get("process_status") or []
        process_records, router_resources = parse_process_status(node_telemetry_raw)
        telemetry_extra = parse_node_telemetry(raw_data.get("node_telemetry") or [])
        per_node_extra = telemetry_extra["per_node_extra"]

        # Merge extra telemetry (uptime, Ethernet ports, Wi-Fi radios, firmware) into router_resources
        if per_node_extra:
            res_by_name_map = {r["mesh_node"]: r for r in router_resources}
            for node_name, extra in per_node_extra.items():
                target = res_by_name_map.get(node_name)
                if target is None:
                    target = {
                        "mesh_node": node_name,
                        "role": extra["role"],
                        "is_main": extra["is_main"],
                        "mac": extra["mac"],
                        "cpu_percent": None,
                        "memory_percent": None,
                        "subsystems": {},
                    }
                    router_resources.append(target)
                    res_by_name_map[node_name] = target
                if extra["uptime_seconds"] is not None:
                    target["uptime_seconds"] = extra["uptime_seconds"]
                if extra["firmware"]:
                    target["firmware"] = extra["firmware"]
                if extra["eth_ports"]:
                    target["eth_ports"] = extra["eth_ports"]
                if extra["wifi_radios"]:
                    target["wifi_radios"] = extra["wifi_radios"]
                if extra["firmware_update_available"] is not None:
                    target["firmware_update_available"] = extra["firmware_update_available"]

        if router_resources:
            res_by_name = {r["mesh_node"]: r for r in router_resources}
            res_by_mac = {r["mac"]: r for r in router_resources if r.get("mac")}
            for node in mesh_nodes:
                matched = res_by_name.get(node["name"]) or (res_by_mac.get(node["mac"]) if node.get("mac") else None)
                if matched:
                    if matched.get("cpu_percent") is not None:
                        node["cpu_percent"] = matched["cpu_percent"]
                    if matched.get("memory_percent") is not None:
                        node["memory_percent"] = matched["memory_percent"]
                    if matched.get("uptime_seconds") is not None:
                        node["uptime_seconds"] = matched["uptime_seconds"]
                    if matched.get("firmware"):
                        node["firmware"] = matched["firmware"]

        online_count = 0
        offline_count = 0
        guest_online_count = 0
        active_records: List[Dict[str, Any]] = []
        active_keys = set()
        active_sat_keys = set()
        active_cwan_keys = set()

        for item in hosts:
            if item.get("Active") is True:
                online_count += 1
                if bool(item.get("IsGuest")):
                    guest_online_count += 1
            else:
                offline_count += 1
                continue

            host_name, device_key = resolve_host_name(item)
            mac = str(item.get("MACAddress") or "").strip().upper()
            ip = str(item.get("IPAddress") or "").strip()
            interface = str(item.get("InterfaceType") or "").strip() or "unknown"
            mesh_node = mac_to_node.get(mac, primary_name)
            rssi_dbm, signal_quality = extract_rssi(item)

            is_slave = bool(item.get("IsSlave"))
            is_satellite_client = (mesh_node != primary_name) and not is_slave
            tx_kb = _safe_float(item.get("TxKBytes"), 0.0)
            rx_kb = _safe_float(item.get("RxKBytes"), 0.0)
            up_kbs = _safe_float(item.get("UpRate"), 0.0)
            down_kbs = _safe_float(item.get("DownRate"), 0.0)

            if is_satellite_client:
                tx_rate, tx_count, tx_sum = self._compute_satellite_rate(device_key, "tx", up_kbs, tx_kb, ts)
                rx_rate, rx_count, rx_sum = self._compute_satellite_rate(device_key, "rx", down_kbs, rx_kb, ts)
                active_sat_keys.add((device_key, "tx"))
                active_sat_keys.add((device_key, "rx"))
            else:
                tx_rate, tx_count, raw_tx_sum = self._compute_lan_counter(device_key, "tx", tx_kb, ts)
                rx_rate, rx_count, raw_rx_sum = self._compute_lan_counter(device_key, "rx", rx_kb, ts)
                tx_sum = raw_tx_sum + self._sat_offset_kb.get((device_key, "tx"), 0.0)
                rx_sum = raw_rx_sum + self._sat_offset_kb.get((device_key, "rx"), 0.0)
                active_keys.add((device_key, "tx"))
                active_keys.add((device_key, "rx"))

            if not is_slave:
                cwan_tx_rate, cwan_tx_count, cwan_tx_sum = self._compute_client_wan_rate(device_key, "tx", up_kbs, ts)
                cwan_rx_rate, cwan_rx_count, cwan_rx_sum = self._compute_client_wan_rate(device_key, "rx", down_kbs, ts)
                active_cwan_keys.add((device_key, "tx"))
                active_cwan_keys.add((device_key, "rx"))
            else:
                cwan_tx_rate = cwan_tx_count = cwan_tx_sum = 0.0
                cwan_rx_rate = cwan_rx_count = cwan_rx_sum = 0.0

            active_records.append(
                {
                    "device_key": device_key,
                    "host": host_name,
                    "mac": mac,
                    "ip": ip,
                    "mesh_node": mesh_node,
                    "interface": interface,
                    "rssi": rssi_dbm,
                    "signal_quality": signal_quality,
                    "active": True,
                    "is_guest": bool(item.get("IsGuest")),
                    "is_hilink": bool(item.get("HiLinkDevice")),
                    "phy_mode": str(item.get("phyMode") or ""),
                    "link_rate_mbps": _safe_int(item.get("rate"), 0),
                    "tx_rate_kbps": tx_rate * 8.0,
                    "rx_rate_kbps": rx_rate * 8.0,
                    "tx_interval_traffic_kb": tx_count,
                    "rx_interval_traffic_kb": rx_count,
                    "tx_total_accumulated_kb": tx_sum,
                    "rx_total_accumulated_kb": rx_sum,
                    "emit_client_wan": not is_slave,
                    "wan_tx_rate_kbps": cwan_tx_rate * 8.0,
                    "wan_rx_rate_kbps": cwan_rx_rate * 8.0,
                    "wan_tx_interval_traffic_kb": cwan_tx_count,
                    "wan_rx_interval_traffic_kb": cwan_rx_count,
                    "wan_tx_total_accumulated_kb": cwan_tx_sum,
                    "wan_rx_total_accumulated_kb": cwan_rx_sum,
                }
            )

        # Synthetic WAN record (strict backward compatibility with host="Wan")
        if wan:
            wan_key = "wan_port_internet"
            up_kbs = _safe_float(wan.get("UpBandwidth"), 0.0)
            down_kbs = _safe_float(wan.get("DownBandwidth"), 0.0)
            tx_rate, tx_count, tx_sum = self._compute_wan_bandwidth(wan_key, "tx", up_kbs, ts)
            rx_rate, rx_count, rx_sum = self._compute_wan_bandwidth(wan_key, "rx", down_kbs, ts)
            active_keys.add((wan_key, "tx"))
            active_keys.add((wan_key, "rx"))

            active_records.append(
                {
                    "device_key": wan_key,
                    "host": "Wan",
                    "mac": "",
                    "ip": "",
                    "mesh_node": primary_name,
                    "interface": "WAN",
                    "rssi": None,
                    "signal_quality": None,
                    "active": True,
                    "is_guest": False,
                    "is_hilink": False,
                    "phy_mode": "",
                    "link_rate_mbps": 0,
                    "tx_rate_kbps": tx_rate * 8.0,
                    "rx_rate_kbps": rx_rate * 8.0,
                    "tx_interval_traffic_kb": tx_count,
                    "rx_interval_traffic_kb": rx_count,
                    "tx_total_accumulated_kb": tx_sum,
                    "rx_total_accumulated_kb": rx_sum,
                }
            )

        # Prune state for disconnected clients so reconnects start cleanly without bogus deltas
        stale_keys = [k for k in self._prev_state if k not in active_keys]
        for k in stale_keys:
            del self._prev_state[k]
        self._sat_active_last_tick = active_sat_keys
        self._cwan_active_last_tick = active_cwan_keys

        # Ensure Prometheus label uniqueness if two distinct active devices share (host, mesh_node, interface)
        seen_label_combos: Dict[Tuple[str, str, str], int] = {}
        for rec in active_records:
            combo = (rec["host"], rec["mesh_node"], rec["interface"])
            count = seen_label_combos.get(combo, 0)
            if count > 0:
                suffix = rec["mac"][-5:].replace(":", "") if rec["mac"] else str(count)
                rec["prom_host"] = f"{rec['host']}_{suffix}"
            else:
                rec["prom_host"] = rec["host"]
            seen_label_combos[combo] = count + 1

        ipv6_conn_status = str(
            wandetect.get("IPv6ConnectionStatus") or wan.get("IPv6ConnectionStatus") or ""
        ).strip()
        wan_ipv6_up: Optional[int] = (
            1 if ipv6_conn_status.lower() == "connected" else 0
        ) if ipv6_conn_status else None

        prometheus_text = self._format_prometheus(
            active_records=active_records,
            mesh_nodes=mesh_nodes,
            online_count=online_count,
            offline_count=offline_count,
            guest_online_count=guest_online_count,
            deviceinfo=deviceinfo,
            wan=wan,
            wandetect=wandetect,
            wan_ipv6_up=wan_ipv6_up,
            scrape_duration=scrape_duration,
            scrape_ts=ts,
            process_records=process_records,
            telemetry_extra=telemetry_extra,
        )

        clickhouse_rows, json_metrics = self._format_outputs(
            active_records,
            dt,
            router_resources=router_resources,
            wan_ipv6_up=wan_ipv6_up,
            guest_online_count=guest_online_count,
        )

        mesh_topology_payload = {
            "timestamp": dt.isoformat(),
            "primary_node": primary_name,
            "online_devices": online_count,
            "offline_devices": offline_count,
            "nodes": mesh_nodes,
            "router_resources": router_resources,
        }

        return {
            "prometheus_text": prometheus_text,
            "clickhouse_rows": clickhouse_rows,
            "json_metrics": json_metrics,
            "mesh_topology": mesh_topology_payload,
            "deviceinfo": deviceinfo,
            "online_devices": online_count,
            "offline_devices": offline_count,
        }

    def _format_outputs(
        self,
        active_records: List[Dict[str, Any]],
        dt: datetime.datetime,
        router_resources: Optional[List[Dict[str, Any]]] = None,
        wan_ipv6_up: Optional[int] = None,
        guest_online_count: int = 0,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        clickhouse_rows: List[Dict[str, Any]] = []
        json_metrics: List[Dict[str, Any]] = []
        iso_ts = dt.isoformat()

        for rec in active_records:
            payload: Dict[str, Any] = {
                "tx_rate_kbps": rec["tx_rate_kbps"],
                "rx_rate_kbps": rec["rx_rate_kbps"],
                "tx_interval_traffic_kb": rec["tx_interval_traffic_kb"],
                "rx_interval_traffic_kb": rec["rx_interval_traffic_kb"],
                "tx_total_accumulated_kb": rec["tx_total_accumulated_kb"],
                "rx_total_accumulated_kb": rec["rx_total_accumulated_kb"],
                "mesh_node": rec["mesh_node"],
                "mac": rec["mac"],
                "ip": rec["ip"],
                "interface": rec["interface"],
                "rssi": rec["rssi"],
                "signal_quality": rec["signal_quality"],
                "active": rec["active"],
                "is_guest": rec["is_guest"],
                "is_hilink": rec["is_hilink"],
                "phy_mode": rec["phy_mode"],
                "link_rate_mbps": rec["link_rate_mbps"],
            }
            if rec.get("emit_client_wan"):
                payload["wan_tx_rate_kbps"] = rec["wan_tx_rate_kbps"]
                payload["wan_rx_rate_kbps"] = rec["wan_rx_rate_kbps"]
                payload["wan_tx_interval_traffic_kb"] = rec["wan_tx_interval_traffic_kb"]
                payload["wan_rx_interval_traffic_kb"] = rec["wan_rx_interval_traffic_kb"]
                payload["wan_tx_total_accumulated_kb"] = rec["wan_tx_total_accumulated_kb"]
                payload["wan_rx_total_accumulated_kb"] = rec["wan_rx_total_accumulated_kb"]
            if rec["host"] == "Wan":
                if router_resources:
                    payload["router_resources"] = router_resources
                if wan_ipv6_up is not None:
                    payload["wan_ipv6_up"] = wan_ipv6_up
                payload["guest_devices_online"] = guest_online_count

            clickhouse_rows.append(
                {
                    "timestamp": dt,
                    "host": rec["host"],
                    "data": json.dumps(payload, ensure_ascii=False),
                }
            )
            json_metrics.append(
                {
                    "timestamp": iso_ts,
                    "host": rec["host"],
                    "data": payload,
                }
            )

        return clickhouse_rows, json_metrics

    def _format_prometheus(
        self,
        active_records: List[Dict[str, Any]],
        mesh_nodes: List[Dict[str, Any]],
        online_count: int,
        offline_count: int,
        deviceinfo: Dict[str, Any],
        wan: Dict[str, Any],
        wandetect: Dict[str, Any],
        scrape_duration: float,
        scrape_ts: float,
        process_records: Optional[List[Dict[str, Any]]] = None,
        guest_online_count: int = 0,
        wan_ipv6_up: Optional[int] = None,
        telemetry_extra: Optional[Dict[str, Any]] = None,
    ) -> str:
        lines: List[str] = []
        prefix = f"huawei_{self.metric_name}"

        # 1. Backward-compatible traffic rate (Kbps)
        lines.append(f"# HELP {prefix}_rate Network traffic rate in Kbps for active devices and WAN")
        lines.append(f"# TYPE {prefix}_rate gauge")
        for rec in active_records:
            for direction, key in (("tx", "tx_rate_kbps"), ("rx", "rx_rate_kbps")):
                labels = _format_labels(
                    {
                        "host": rec["prom_host"],
                        "direction": direction,
                        "unit": "Kbps",
                        "mesh_node": rec["mesh_node"],
                        "interface": rec["interface"],
                    }
                )
                lines.append(f"{prefix}_rate{labels} {rec[key]}")

        # 2. Backward-compatible traffic count (interval KBytes)
        lines.append(f"# HELP {prefix}_count Network traffic transferred in the last scrape interval in KBytes")
        lines.append(f"# TYPE {prefix}_count gauge")
        for rec in active_records:
            for direction, key in (("tx", "tx_interval_traffic_kb"), ("rx", "rx_interval_traffic_kb")):
                labels = _format_labels(
                    {
                        "host": rec["prom_host"],
                        "direction": direction,
                        "unit": "KBytes",
                        "mesh_node": rec["mesh_node"],
                        "interface": rec["interface"],
                    }
                )
                lines.append(f"{prefix}_count{labels} {rec[key]}")

        # 3. Backward-compatible traffic sum (total accumulated KBytes)
        lines.append(f"# HELP {prefix}_sum Total accumulated network traffic in KBytes")
        lines.append(f"# TYPE {prefix}_sum counter")
        for rec in active_records:
            for direction, key in (("tx", "tx_total_accumulated_kb"), ("rx", "rx_total_accumulated_kb")):
                labels = _format_labels(
                    {
                        "host": rec["prom_host"],
                        "direction": direction,
                        "unit": "KBytes",
                        "mesh_node": rec["mesh_node"],
                        "interface": rec["interface"],
                    }
                )
                lines.append(f"{prefix}_sum{labels} {rec[key]}")

        # 3b. Uniform per-client WAN-only traffic (UpRate/DownRate, excludes local LAN-to-LAN)
        cwan_records = [r for r in active_records if r.get("emit_client_wan")]
        if cwan_records:
            lines.append("# HELP huawei_client_wan_traffic_rate Per-client WAN-only traffic rate in Kbps (excludes local LAN-to-LAN)")
            lines.append("# TYPE huawei_client_wan_traffic_rate gauge")
            for rec in cwan_records:
                for direction, key in (("tx", "wan_tx_rate_kbps"), ("rx", "wan_rx_rate_kbps")):
                    labels = _format_labels(
                        {
                            "host": rec["prom_host"],
                            "direction": direction,
                            "unit": "Kbps",
                            "mesh_node": rec["mesh_node"],
                            "interface": rec["interface"],
                        }
                    )
                    lines.append(f"huawei_client_wan_traffic_rate{labels} {rec[key]}")

            lines.append("# HELP huawei_client_wan_traffic_count Per-client WAN-only traffic transferred in the last scrape interval in KBytes")
            lines.append("# TYPE huawei_client_wan_traffic_count gauge")
            for rec in cwan_records:
                for direction, key in (("tx", "wan_tx_interval_traffic_kb"), ("rx", "wan_rx_interval_traffic_kb")):
                    labels = _format_labels(
                        {
                            "host": rec["prom_host"],
                            "direction": direction,
                            "unit": "KBytes",
                            "mesh_node": rec["mesh_node"],
                            "interface": rec["interface"],
                        }
                    )
                    lines.append(f"huawei_client_wan_traffic_count{labels} {rec[key]}")

            lines.append("# HELP huawei_client_wan_traffic_sum Per-client WAN-only accumulated traffic in KBytes (excludes local LAN-to-LAN)")
            lines.append("# TYPE huawei_client_wan_traffic_sum counter")
            for rec in cwan_records:
                for direction, key in (("tx", "wan_tx_total_accumulated_kb"), ("rx", "wan_rx_total_accumulated_kb")):
                    labels = _format_labels(
                        {
                            "host": rec["prom_host"],
                            "direction": direction,
                            "unit": "KBytes",
                            "mesh_node": rec["mesh_node"],
                            "interface": rec["interface"],
                        }
                    )
                    lines.append(f"huawei_client_wan_traffic_sum{labels} {rec[key]}")

        # 4. Wi-Fi RSSI (dBm) and signal quality (0-100) for active wireless clients
        rssi_records = [r for r in active_records if r["rssi"] is not None]
        if rssi_records:
            lines.append("# HELP huawei_device_rssi_dbm Wi-Fi RSSI in dBm for active wireless devices")
            lines.append("# TYPE huawei_device_rssi_dbm gauge")
            for rec in rssi_records:
                labels = _format_labels(
                    {
                        "host": rec["prom_host"],
                        "mac": rec["mac"],
                        "mesh_node": rec["mesh_node"],
                        "interface": rec["interface"],
                    }
                )
                lines.append(f"huawei_device_rssi_dbm{labels} {rec['rssi']}")

        quality_records = [r for r in active_records if r["signal_quality"] is not None]
        if quality_records:
            lines.append("# HELP huawei_device_signal_quality Wi-Fi signal quality (0-100) for active wireless devices")
            lines.append("# TYPE huawei_device_signal_quality gauge")
            for rec in quality_records:
                labels = _format_labels(
                    {
                        "host": rec["prom_host"],
                        "mac": rec["mac"],
                        "mesh_node": rec["mesh_node"],
                        "interface": rec["interface"],
                    }
                )
                lines.append(f"huawei_device_signal_quality{labels} {rec['signal_quality']}")

        link_rate_records = [r for r in active_records if (r["link_rate_mbps"] or 0) > 0]
        if link_rate_records:
            lines.append("# HELP huawei_device_link_rate_mbps Negotiated Wi-Fi PHY link rate in Mbps for active wireless devices")
            lines.append("# TYPE huawei_device_link_rate_mbps gauge")
            for rec in link_rate_records:
                labels = _format_labels(
                    {
                        "host": rec["prom_host"],
                        "mac": rec["mac"],
                        "mesh_node": rec["mesh_node"],
                        "interface": rec["interface"],
                    }
                )
                lines.append(f"huawei_device_link_rate_mbps{labels} {rec['link_rate_mbps']}")

        # 5. HarmonyOS Mesh+ node status and client counts
        if mesh_nodes:
            lines.append("# HELP huawei_mesh_node_online HarmonyOS Mesh+ node online status (1=online, 0=offline)")
            lines.append("# TYPE huawei_mesh_node_online gauge")
            for node in mesh_nodes:
                labels = _format_labels(
                    {
                        "mesh_node": node["name"],
                        "role": node["role"],
                        "mac": node["mac"],
                    }
                )
                lines.append(f"huawei_mesh_node_online{labels} {1 if node['online'] else 0}")

            lines.append("# HELP huawei_mesh_node_clients Number of active clients connected to each Mesh node")
            lines.append("# TYPE huawei_mesh_node_clients gauge")
            for node in mesh_nodes:
                labels = _format_labels(
                    {
                        "mesh_node": node["name"],
                        "role": node["role"],
                    }
                )
                lines.append(f"huawei_mesh_node_clients{labels} {node['active_clients']}")

        # 6. Global online / offline / guest device counts
        lines.append("# HELP huawei_devices_online_total Total number of active (online) devices reported by the router")
        lines.append("# TYPE huawei_devices_online_total gauge")
        lines.append(f"huawei_devices_online_total {online_count}")

        lines.append("# HELP huawei_devices_offline_total Total number of inactive (offline) devices known by the router")
        lines.append("# TYPE huawei_devices_offline_total gauge")
        lines.append(f"huawei_devices_offline_total {offline_count}")

        lines.append("# HELP huawei_devices_guest_online_total Total number of active devices connected to the guest Wi-Fi network")
        lines.append("# TYPE huawei_devices_guest_online_total gauge")
        lines.append(f"huawei_devices_guest_online_total {guest_online_count}")

        # 7. Router deviceinfo & WAN status
        router_uptime = _safe_int(deviceinfo.get("UpTime"))
        if router_uptime is not None:
            model = str(deviceinfo.get("FriendlyName") or deviceinfo.get("DeviceName") or "unknown")
            firmware = str(deviceinfo.get("SoftwareVersion") or "unknown")
            labels = _format_labels({"model": model, "firmware": firmware})
            lines.append("# HELP huawei_router_uptime_seconds Router uptime in seconds")
            lines.append("# TYPE huawei_router_uptime_seconds gauge")
            lines.append(f"huawei_router_uptime_seconds{labels} {router_uptime}")

        conn_status = str(wandetect.get("ConnectionStatus") or wan.get("ConnectionStatus") or "")
        access_status = str(wandetect.get("AccessStatus") or wan.get("AccessStatus") or "")
        if conn_status or access_status:
            wan_up = 1 if (conn_status.lower() == "connected" and access_status.lower() in ("up", "")) else 0
            access_type = str(wandetect.get("AccessType") or wan.get("AccessType") or "unknown")
            conn_type = str(wandetect.get("ConnectionType") or wan.get("ConnectionType") or "unknown")
            labels = _format_labels({"access_type": access_type, "connection_type": conn_type})
            lines.append("# HELP huawei_wan_status WAN link connectivity status (1=connected, 0=disconnected)")
            lines.append("# TYPE huawei_wan_status gauge")
            lines.append(f"huawei_wan_status{labels} {wan_up}")

        wan_uptime = _safe_int(wandetect.get("Uptime"))
        if wan_uptime is not None:
            lines.append("# HELP huawei_wan_uptime_seconds WAN connection uptime in seconds")
            lines.append("# TYPE huawei_wan_uptime_seconds gauge")
            lines.append(f"huawei_wan_uptime_seconds {wan_uptime}")

        if wan_ipv6_up is not None:
            ipv6_type = str(
                wandetect.get("IPv6AddressingType") or wan.get("IPv6AddrType") or "unknown"
            )
            labels = _format_labels({"addressing_type": ipv6_type})
            lines.append("# HELP huawei_wan_ipv6_status WAN IPv6 connectivity status (1=connected, 0=disconnected)")
            lines.append("# TYPE huawei_wan_ipv6_status gauge")
            lines.append(f"huawei_wan_ipv6_status{labels} {wan_ipv6_up}")

        # 7b. Router CPU & Memory usage (%) across all discovered Mesh nodes
        if process_records:
            lines.append("# HELP huawei_router_cpu_usage_percent Router CPU usage percentage (0-100) per Mesh node and subsystem")
            lines.append("# TYPE huawei_router_cpu_usage_percent gauge")
            for proc in process_records:
                labels = _format_labels(
                    {
                        "mesh_node": proc["mesh_node"],
                        "role": proc["role"],
                        "is_main": proc["is_main"],
                        "subsystem": proc["subsystem"],
                    }
                )
                lines.append(f"huawei_router_cpu_usage_percent{labels} {proc['cpu_percent']}")

            lines.append("# HELP huawei_router_memory_usage_percent Router memory usage percentage (0-100) per Mesh node and subsystem")
            lines.append("# TYPE huawei_router_memory_usage_percent gauge")
            for proc in process_records:
                labels = _format_labels(
                    {
                        "mesh_node": proc["mesh_node"],
                        "role": proc["role"],
                        "is_main": proc["is_main"],
                        "subsystem": proc["subsystem"],
                    }
                )
                lines.append(f"huawei_router_memory_usage_percent{labels} {proc['memory_percent']}")

        # 7c. Multi-node uptime, Ethernet physical ports, Wi-Fi radios, and firmware update status
        extra = telemetry_extra or {}
        node_uptimes = extra.get("node_uptimes") or []
        if node_uptimes:
            lines.append("# HELP huawei_mesh_node_uptime_seconds Uptime in seconds for each discovered Mesh node")
            lines.append("# TYPE huawei_mesh_node_uptime_seconds gauge")
            for item in node_uptimes:
                labels = _format_labels(
                    {
                        "mesh_node": item["mesh_node"],
                        "role": item["role"],
                        "model": item["model"],
                        "firmware": item["firmware"],
                    }
                )
                lines.append(f"huawei_mesh_node_uptime_seconds{labels} {item['uptime_seconds']}")

        eth_ports = extra.get("eth_ports") or []
        if eth_ports:
            lines.append("# HELP huawei_eth_port_status Physical Ethernet port link status per Mesh node (1=up, 0=down)")
            lines.append("# TYPE huawei_eth_port_status gauge")
            for item in eth_ports:
                labels = _format_labels(
                    {
                        "mesh_node": item["mesh_node"],
                        "role": item["role"],
                        "port": item["port"],
                    }
                )
                lines.append(f"huawei_eth_port_status{labels} {item['status']}")

            lines.append("# HELP huawei_eth_port_speed_mbps Negotiated Ethernet port speed in Mbps per Mesh node")
            lines.append("# TYPE huawei_eth_port_speed_mbps gauge")
            for item in eth_ports:
                labels = _format_labels(
                    {
                        "mesh_node": item["mesh_node"],
                        "role": item["role"],
                        "port": item["port"],
                    }
                )
                lines.append(f"huawei_eth_port_speed_mbps{labels} {item['speed_mbps']}")

        wifi_radios = extra.get("wifi_radios") or []
        if wifi_radios:
            lines.append("# HELP huawei_wifi_radio_enabled Wi-Fi radio state per Mesh node and band (1=enabled, 0=disabled)")
            lines.append("# TYPE huawei_wifi_radio_enabled gauge")
            for item in wifi_radios:
                labels = _format_labels(
                    {
                        "mesh_node": item["mesh_node"],
                        "role": item["role"],
                        "band": item["band"],
                    }
                )
                lines.append(f"huawei_wifi_radio_enabled{labels} {item['enabled']}")

            ch_radios = [r for r in wifi_radios if r.get("channel") is not None]
            if ch_radios:
                lines.append("# HELP huawei_wifi_radio_channel Active Wi-Fi channel per Mesh node and band")
                lines.append("# TYPE huawei_wifi_radio_channel gauge")
                for item in ch_radios:
                    labels = _format_labels(
                        {
                            "mesh_node": item["mesh_node"],
                            "role": item["role"],
                            "band": item["band"],
                            "bandwidth": item["bandwidth"],
                        }
                    )
                    lines.append(f"huawei_wifi_radio_channel{labels} {item['channel']}")

            bw_radios = [r for r in wifi_radios if r.get("bandwidth_mhz") is not None]
            if bw_radios:
                lines.append("# HELP huawei_wifi_radio_bandwidth_mhz Maximum negotiated Wi-Fi channel width in MHz per Mesh node and band")
                lines.append("# TYPE huawei_wifi_radio_bandwidth_mhz gauge")
                for item in bw_radios:
                    labels = _format_labels(
                        {
                            "mesh_node": item["mesh_node"],
                            "role": item["role"],
                            "band": item["band"],
                        }
                    )
                    lines.append(f"huawei_wifi_radio_bandwidth_mhz{labels} {item['bandwidth_mhz']}")

            pwr_radios = [r for r in wifi_radios if r.get("tx_power_percent") is not None]
            if pwr_radios:
                lines.append("# HELP huawei_wifi_radio_tx_power_percent Wi-Fi radio transmit power percentage (0-100) per Mesh node and band")
                lines.append("# TYPE huawei_wifi_radio_tx_power_percent gauge")
                for item in pwr_radios:
                    labels = _format_labels(
                        {
                            "mesh_node": item["mesh_node"],
                            "role": item["role"],
                            "band": item["band"],
                        }
                    )
                    lines.append(f"huawei_wifi_radio_tx_power_percent{labels} {item['tx_power_percent']}")

        fw_states = extra.get("firmware_states") or []
        if fw_states:
            lines.append("# HELP huawei_router_firmware_update_available Whether a newer firmware version is available (1=yes, 0=no)")
            lines.append("# TYPE huawei_router_firmware_update_available gauge")
            for item in fw_states:
                labels = _format_labels(
                    {
                        "mesh_node": item["mesh_node"],
                        "role": item["role"],
                        "current_version": item["current_version"],
                        "latest_version": item["latest_version"],
                    }
                )
                lines.append(f"huawei_router_firmware_update_available{labels} {item['update_available']}")

        # 8. Exporter self-observability
        lines.append("# HELP huawei_exporter_scrape_success Whether the last router scrape succeeded (1=yes, 0=no)")
        lines.append("# TYPE huawei_exporter_scrape_success gauge")
        lines.append("huawei_exporter_scrape_success 1")

        lines.append("# HELP huawei_exporter_last_scrape_timestamp_seconds Unix timestamp of the last successful scrape")
        lines.append("# TYPE huawei_exporter_last_scrape_timestamp_seconds gauge")
        lines.append(f"huawei_exporter_last_scrape_timestamp_seconds {scrape_ts:.3f}")

        lines.append("# HELP huawei_exporter_scrape_duration_seconds Duration of the last router scrape in seconds")
        lines.append("# TYPE huawei_exporter_scrape_duration_seconds gauge")
        lines.append(f"huawei_exporter_scrape_duration_seconds {scrape_duration:.4f}")

        return "\n".join(lines) + "\n"
