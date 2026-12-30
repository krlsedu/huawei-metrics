import datetime
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from app import MetricsState, ScrapeWorker, create_app
from service.ClickHouseDb import ClickHouseDb, is_clickhouse_enabled
from services.Huawei import (
    HuaweiAuthError,
    HuaweiClient,
    compute_scram_client_proof,
    is_session_expired_response,
    parse_csrf_meta,
)
from services.Metrics import (
    MetricsCollector,
    extract_rssi,
    parse_mesh_topology,
    parse_node_telemetry,
    parse_process_status,
)


def _make_sample_raw_data(tx_primary="1000", rx_primary="2000", tx_sat="500", rx_sat="800"):
    return {
        "deviceinfo": {
            "FriendlyName": "HUAWEI WiFi AX3 Pro",
            "DeviceName": "Huawei",
            "SoftwareVersion": "2.1.0.202(C504)",
            "UpTime": 123456,
        },
        "wan": {
            "UpBandwidth": 10,
            "DownBandwidth": 50,
            "ConnectionStatus": "Connected",
            "AccessStatus": "Up",
            "AccessType": "Ethernet",
            "ConnectionType": "IP_Routed",
        },
        "wandetect": {
            "ConnectionStatus": "Connected",
            "AccessStatus": "Up",
            "AccessType": "Ethernet",
            "ConnectionType": "IP_Routed",
            "Uptime": 123400,
        },
        "topology": [
            {
                "MACAddress": "AA:AA:AA:AA:AA:01",
                "Active": True,
                "HiLinkType": "None",
                "ConnectedDevices": [],
            },
            {
                "MACAddress": "BB:BB:BB:BB:BB:01",
                "Active": True,
                "HiLinkType": "Device",
                "ConnectedDevices": [
                    {
                        "MACAddress": "CC:CC:CC:CC:CC:01",
                        "Active": True,
                        "HiLinkType": "None",
                        "ConnectedDevices": [],
                    }
                ],
            },
            {
                "MACAddress": "00:00:00:00:00:01",
                "routerSelf": True,
            },
        ],
        "hosts": [
            {
                "ID": "host-primary-wifi",
                "HostName": "Laptop",
                "ActualName": "Laptop",
                "MACAddress": "AA:AA:AA:AA:AA:01",
                "IPAddress": "192.168.3.10",
                "Active": True,
                "InterfaceType": "5GHz",
                "TxKBytes": tx_primary,
                "RxKBytes": rx_primary,
                "staRssi": -46,
                "rssi": 60,
                "IsGuest": False,
                "HiLinkDevice": False,
                "IsSlave": False,
                "phyMode": "802.11ax",
                "rate": 1201,
            },
            {
                "ID": "host-primary-lan",
                "HostName": "Laptop",
                "ActualName": "",
                "MACAddress": "AA:AA:AA:AA:AA:02",
                "IPAddress": "192.168.3.11",
                "Active": True,
                "InterfaceType": "LAN",
                "TxKBytes": "3000",
                "RxKBytes": "4000",
                "staRssi": 0,
                "rssi": 0,
                "IsGuest": False,
                "HiLinkDevice": False,
                "IsSlave": False,
            },
            {
                "ID": "sat-node-1",
                "HostName": "HUAWEI-AX3S",
                "ActualName": "",
                "MACAddress": "BB:BB:BB:BB:BB:01",
                "IPAddress": "192.168.3.2",
                "Active": True,
                "InterfaceType": "5GHz",
                "TxKBytes": "0",
                "RxKBytes": "0",
                "staRssi": -73,
                "rssi": 26,
                "IsGuest": False,
                "HiLinkDevice": True,
                "IsSlave": True,
            },
            {
                "ID": "host-sat-cam",
                "HostName": "OutdoorCam",
                "ActualName": "OutdoorCam",
                "MACAddress": "CC:CC:CC:CC:CC:01",
                "IPAddress": "192.168.3.50",
                "Active": True,
                "InterfaceType": "2.4GHz",
                "TxKBytes": tx_sat,
                "RxKBytes": rx_sat,
                "staRssi": 0,
                "rssi": 38,
                "IsGuest": False,
                "HiLinkDevice": False,
                "IsSlave": False,
            },
            {
                "ID": "host-offline-old",
                "HostName": "OldPhone",
                "ActualName": "OldPhone",
                "MACAddress": "DD:DD:DD:DD:DD:01",
                "IPAddress": "192.168.3.99",
                "Active": False,
                "InterfaceType": "5GHz",
                "TxKBytes": "999999",
                "RxKBytes": "999999",
                "staRssi": -80,
                "rssi": 20,
                "IsGuest": False,
                "HiLinkDevice": False,
                "IsSlave": False,
            },
        ],
    }


class TestHuaweiClient(unittest.TestCase):
    def test_parse_csrf_meta(self):
        html = (
            '<html><head>'
            '<meta name="csrf_param" content="PARAM123"/>'
            '<meta name="csrf_token" content="TOKEN456"/>'
            '</head></html>'
        )
        self.assertEqual(parse_csrf_meta(html), ("PARAM123", "TOKEN456"))
        self.assertEqual(parse_csrf_meta("<html></html>"), (None, None))

    def test_scram_client_proof_deterministic(self):
        proof_inv = compute_scram_client_proof(
            password="secret",
            salt_hex="00112233445566778899aabbccddeeff",
            iterations=100,
            first_nonce="a" * 64,
            server_nonce="b" * 64,
            inverted_hmac=True,
        )
        proof_std = compute_scram_client_proof(
            password="secret",
            salt_hex="00112233445566778899aabbccddeeff",
            iterations=100,
            first_nonce="a" * 64,
            server_nonce="b" * 64,
            inverted_hmac=False,
        )
        self.assertEqual(len(proof_inv), 64)
        self.assertEqual(len(proof_std), 64)
        self.assertNotEqual(proof_inv, proof_std)

    def test_is_session_expired_response(self):
        self.assertTrue(is_session_expired_response(401, "", None))
        self.assertTrue(is_session_expired_response(404, "", None))
        self.assertTrue(is_session_expired_response(200, "<html>login</html>", None))
        self.assertTrue(is_session_expired_response(200, '{"err": 1}', {"err": 1}))
        self.assertTrue(is_session_expired_response(200, '{"errorCategory": "Menu.csrf_err"}', {"errorCategory": "Menu.csrf_err"}))
        self.assertFalse(is_session_expired_response(200, "[]", []))

    def test_login_and_auto_reauth_on_404(self):
        mock_session = MagicMock()
        mock_session.headers = {}
        mock_session.cookies = MagicMock()

        html_resp = MagicMock(status_code=200, text='<meta name="csrf_param" content="P1"><meta name="csrf_token" content="T1">')
        nonce_resp = MagicMock(status_code=200, headers={})
        nonce_resp.json.return_value = {
            "err": 0,
            "salt": "00112233445566778899aabbccddeeff",
            "iterations": 100,
            "servernonce": "f" * 64,
            "csrf_param": "P2",
            "csrf_token": "T2",
        }
        proof_resp = MagicMock(status_code=200)
        proof_resp.json.return_value = {"err": 0}

        expired_404 = MagicMock(status_code=404, text="")
        expired_404.json.side_effect = ValueError("empty body")
        ok_resp = MagicMock(status_code=200, text='[{"Active": true}]')
        ok_resp.json.return_value = [{"Active": True}]

        mock_session.get.side_effect = [html_resp, expired_404, html_resp, ok_resp]
        mock_session.post.side_effect = [nonce_resp, proof_resp, nonce_resp, proof_resp]

        client = HuaweiClient(host="192.168.3.1", user="admin", password="pwd", session=mock_session)
        result = client.get_json("/api/system/HostInfo")

        self.assertEqual(result, [{"Active": True}])
        self.assertEqual(mock_session.post.call_count, 4)

    def test_login_and_auto_reauth_once(self):
        mock_session = MagicMock()
        mock_session.headers = {}
        mock_session.cookies = MagicMock()

        html_resp = MagicMock(status_code=200, text='<meta name="csrf_param" content="P1"><meta name="csrf_token" content="T1">')
        nonce_resp = MagicMock(status_code=200, headers={})
        nonce_resp.json.return_value = {
            "err": 0,
            "salt": "00112233445566778899aabbccddeeff",
            "iterations": 100,
            "servernonce": "f" * 64,
            "csrf_param": "P2",
            "csrf_token": "T2",
        }
        proof_resp = MagicMock(status_code=200)
        proof_resp.json.return_value = {"err": 0}

        expired_resp = MagicMock(status_code=401, text="Unauthorized")
        expired_resp.json.side_effect = ValueError("not json")
        ok_resp = MagicMock(status_code=200, text='[{"Active": true}]')
        ok_resp.json.return_value = [{"Active": True}]

        # Call sequence: login1 (get html), get_json -> 401 -> login2 (get html), get_json -> 200
        mock_session.get.side_effect = [html_resp, expired_resp, html_resp, ok_resp]
        mock_session.post.side_effect = [nonce_resp, proof_resp, nonce_resp, proof_resp]

        client = HuaweiClient(host="192.168.3.1", user="admin", password="pwd", session=mock_session)
        result = client.get_json("/api/system/HostInfo")

        self.assertEqual(result, [{"Active": True}])
        self.assertEqual(mock_session.post.call_count, 4)

    def test_login_stops_on_lockout(self):
        mock_session = MagicMock()
        mock_session.headers = {}
        mock_session.cookies = MagicMock()

        html_resp = MagicMock(status_code=200, text='<meta name="csrf_param" content="P1"><meta name="csrf_token" content="T1">')
        nonce_resp = MagicMock(status_code=200, headers={})
        nonce_resp.json.return_value = {
            "err": 0,
            "salt": "00112233445566778899aabbccddeeff",
            "iterations": 100,
            "servernonce": "f" * 64,
        }
        lockout_resp = MagicMock(status_code=200)
        lockout_resp.json.return_value = {"err": 1, "wait_time": 60}

        mock_session.get.return_value = html_resp
        mock_session.post.side_effect = [nonce_resp, lockout_resp]

        client = HuaweiClient(host="192.168.3.1", user="admin", password="wrong", session=mock_session)
        with self.assertRaises(HuaweiAuthError):
            client.login()
        # Should NOT retry second SCRAM mode when lockout wait_time is reported
        self.assertEqual(mock_session.post.call_count, 2)


class TestMeshAndMetrics(unittest.TestCase):
    def test_extract_rssi(self):
        self.assertEqual(extract_rssi({"InterfaceType": "5GHz", "staRssi": -46, "rssi": 60}), (-46, 60))
        self.assertEqual(extract_rssi({"InterfaceType": "2.4GHz", "staRssi": 0, "rssi": 38}), (-62, 38))
        self.assertEqual(extract_rssi({"InterfaceType": "LAN", "staRssi": 0, "rssi": 0}), (None, None))

    def test_parse_mesh_topology_with_satellite(self):
        raw = _make_sample_raw_data()
        mac_to_node, nodes = parse_mesh_topology(raw["topology"], raw["hosts"], primary_name="HUAWEI WiFi AX3 Pro")

        self.assertEqual(mac_to_node["AA:AA:AA:AA:AA:01"], "HUAWEI WiFi AX3 Pro")
        self.assertEqual(mac_to_node["CC:CC:CC:CC:CC:01"], "HUAWEI-AX3S")

        nodes_by_name = {n["name"]: n for n in nodes}
        self.assertIn("HUAWEI WiFi AX3 Pro", nodes_by_name)
        self.assertIn("HUAWEI-AX3S", nodes_by_name)
        self.assertEqual(nodes_by_name["HUAWEI WiFi AX3 Pro"]["role"], "primary")
        self.assertEqual(nodes_by_name["HUAWEI WiFi AX3 Pro"]["active_clients"], 2)  # Laptop 5GHz + Laptop LAN
        self.assertEqual(nodes_by_name["HUAWEI-AX3S"]["role"], "satellite")
        self.assertTrue(nodes_by_name["HUAWEI-AX3S"]["online"])
        self.assertEqual(nodes_by_name["HUAWEI-AX3S"]["active_clients"], 1)  # OutdoorCam

    def test_active_filter_counter_reset_and_prometheus_spec(self):
        collector = MetricsCollector()
        dt = datetime.datetime(2026, 12, 21, 20, 0, 0, tzinfo=datetime.timezone.utc)

        # Scrape 1 (initial)
        snap1 = collector.process_scrape(_make_sample_raw_data("1000", "2000", "500", "800"), scrape_duration=0.12, now_ts=1000.0, now_dt=dt)
        prom1 = snap1["prometheus_text"]

        # Offline client must NOT appear in traffic/RSSI or ClickHouse
        self.assertNotIn("OldPhone", prom1)
        self.assertIn("huawei_devices_online_total 4", prom1)
        self.assertIn("huawei_devices_offline_total 1", prom1)

        # Valid Prometheus # HELP / # TYPE emitted once per metric family
        self.assertEqual(prom1.count("# HELP huawei_network_traffic_rate "), 1)
        self.assertEqual(prom1.count("# TYPE huawei_network_traffic_rate gauge"), 1)
        self.assertNotIn("#HELP", prom1)

        # Mesh labels & RSSI present
        self.assertIn('host="OutdoorCam", direction="tx", unit="Kbps", mesh_node="HUAWEI-AX3S", interface="2.4GHz"', prom1)
        self.assertIn('huawei_device_rssi_dbm{host="OutdoorCam", mac="CC:CC:CC:CC:CC:01", mesh_node="HUAWEI-AX3S", interface="2.4GHz"} -62', prom1)
        self.assertIn('huawei_device_link_rate_mbps{host="Laptop", mac="AA:AA:AA:AA:AA:01", mesh_node="HUAWEI WiFi AX3 Pro", interface="5GHz"} 1201', prom1)
        self.assertIn('huawei_mesh_node_online{mesh_node="HUAWEI-AX3S", role="satellite", mac="BB:BB:BB:BB:BB:01"} 1', prom1)

        # ClickHouse schema compatibility (timestamp, host, data) + enriched JSON
        ch_rows = snap1["clickhouse_rows"]
        ch_hosts = [r["host"] for r in ch_rows]
        self.assertNotIn("OldPhone", ch_hosts)
        self.assertIn("Wan", ch_hosts)
        cam_row = next(r for r in ch_rows if r["host"] == "OutdoorCam")
        self.assertEqual(set(cam_row.keys()), {"timestamp", "host", "data"})
        cam_data = json.loads(cam_row["data"])
        self.assertEqual(cam_data["mesh_node"], "HUAWEI-AX3S")
        self.assertEqual(cam_data["rssi"], -62)
        self.assertEqual(cam_data["signal_quality"], 38)
        self.assertTrue(cam_data["active"])

        # Scrape 2 (+15s): normal increase (+150 KB tx on Laptop -> 10 KB/s = 80 Kbps)
        snap2 = collector.process_scrape(_make_sample_raw_data("1150", "2300", "500", "800"), scrape_duration=0.10, now_ts=1015.0, now_dt=dt)
        laptop_wifi = next(r for r in snap2["json_metrics"] if r["host"] == "Laptop" and r["data"]["interface"] == "5GHz")
        self.assertAlmostEqual(laptop_wifi["data"]["tx_interval_traffic_kb"], 150.0)
        self.assertAlmostEqual(laptop_wifi["data"]["tx_rate_kbps"], 80.0)
        # OutdoorCam had no delta -> rate drops to 0.0
        cam_idle = next(r for r in snap2["json_metrics"] if r["host"] == "OutdoorCam")
        self.assertEqual(cam_idle["data"]["tx_rate_kbps"], 0.0)

        # Scrape 3 (+30s): COUNTER RESET on Laptop (1150 -> 50) -> MUST NOT be negative
        snap3 = collector.process_scrape(_make_sample_raw_data("50", "100", "500", "800"), scrape_duration=0.10, now_ts=1030.0, now_dt=dt)
        laptop_reset = next(r for r in snap3["json_metrics"] if r["host"] == "Laptop" and r["data"]["interface"] == "5GHz")
        self.assertEqual(laptop_reset["data"]["tx_interval_traffic_kb"], 0.0)
        self.assertEqual(laptop_reset["data"]["tx_rate_kbps"], 0.0)
        self.assertEqual(laptop_reset["data"]["tx_total_accumulated_kb"], 50.0)

    def test_null_and_missing_fields_defensive(self):
        raw = _make_sample_raw_data()
        raw["hosts"][0]["TxKBytes"] = None
        raw["hosts"][0]["RxKBytes"] = ""
        collector = MetricsCollector()
        snap = collector.process_scrape(raw, now_ts=1000.0)
        self.assertIn("huawei_network_traffic_rate", snap["prometheus_text"])

    def test_30s_flush_cycle_no_sawtooth_and_idle_timeout(self):
        """Regression test for Task #209: 30s router flush on 15s scrape loop."""
        collector = MetricsCollector(idle_timeout_seconds=65.0)
        dt = datetime.datetime(2026, 12, 22, 9, 0, 0, tzinfo=datetime.timezone.utc)

        def laptop_tx(snap):
            rec = next(r for r in snap["json_metrics"] if r["host"] == "Laptop" and r["data"]["interface"] == "5GHz")
            return rec["data"]["tx_rate_kbps"], rec["data"]["tx_interval_traffic_kb"]

        # t=0: initial reading 1000 KB
        s0 = collector.process_scrape(_make_sample_raw_data("1000", "2000"), now_ts=1000.0, now_dt=dt)
        self.assertEqual(laptop_tx(s0), (0.0, 0.0))

        # t=15: router hasn't flushed yet (still 1000 KB) -> rate 0, interval 0, anchor stays at t=0
        s1 = collector.process_scrape(_make_sample_raw_data("1000", "2000"), now_ts=1015.0, now_dt=dt)
        self.assertEqual(laptop_tx(s1), (0.0, 0.0))

        # t=30: router flushes +300 KB over 30s -> real rate = (300/30)*8 = 80 Kbps (NOT 160 Kbps!)
        s2 = collector.process_scrape(_make_sample_raw_data("1300", "2000"), now_ts=1030.0, now_dt=dt)
        rate2, interval2 = laptop_tx(s2)
        self.assertAlmostEqual(rate2, 80.0)
        self.assertAlmostEqual(interval2, 300.0)

        # t=45: intermediate tick without flush -> holds 80 Kbps (no sawtooth drop to 0) AND interval_kb == 0 (no double-count)
        s3 = collector.process_scrape(_make_sample_raw_data("1300", "2000"), now_ts=1045.0, now_dt=dt)
        rate3, interval3 = laptop_tx(s3)
        self.assertAlmostEqual(rate3, 80.0)
        self.assertEqual(interval3, 0.0)

        # t=60: next 30s flush (+300 KB over 30s) -> stays steady at 80 Kbps
        s4 = collector.process_scrape(_make_sample_raw_data("1600", "2000"), now_ts=1060.0, now_dt=dt)
        rate4, interval4 = laptop_tx(s4)
        self.assertAlmostEqual(rate4, 80.0)
        self.assertAlmostEqual(interval4, 300.0)

        # t=130 (+70s > idle_timeout=65s without change): drops cleanly to 0.0
        s5 = collector.process_scrape(_make_sample_raw_data("1600", "2000"), now_ts=1130.0, now_dt=dt)
        self.assertEqual(laptop_tx(s5), (0.0, 0.0))

        # t=145 (+15s after idle reset): new burst of +150 KB uses 15s anchor (80 Kbps), not diluted over 85s
        s6 = collector.process_scrape(_make_sample_raw_data("1750", "2000"), now_ts=1145.0, now_dt=dt)
        rate6, interval6 = laptop_tx(s6)
        self.assertAlmostEqual(rate6, 80.0)
        self.assertAlmostEqual(interval6, 150.0)


class TestClickHouseOptional(unittest.TestCase):
    def test_disabled_when_ch_host_unset(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(is_clickhouse_enabled())
            db = ClickHouseDb()
            self.assertFalse(db.enabled)
            self.assertTrue(db.save_network_metrics([{"timestamp": "t", "host": "h", "data": "{}"}]))

    def test_init_ttl_and_finally_close_on_error(self):
        mock_client = MagicMock()
        db = ClickHouseDb(host="clickhouse", port=8123, username="admin", password="pwd", ttl_days=90, auto_init=False)
        with patch.object(db, "get_ch_client", return_value=mock_client):
            self.assertTrue(db.init_db())
            self.assertEqual(mock_client.command.call_count, 2)
            self.assertIn("INTERVAL 90 DAY", mock_client.command.call_args_list[0][0][0])
            self.assertIn("MODIFY TTL", mock_client.command.call_args_list[1][0][0])
            mock_client.close.assert_called_once()

            mock_client.reset_mock()
            mock_client.insert.side_effect = RuntimeError("db down")
            ok = db.save_network_metrics([{"timestamp": "t", "host": "h", "data": "{}"}])
            self.assertFalse(ok)
            self.assertIn("db down", db.last_error)
            mock_client.close.assert_called_once()


class TestFlaskAppAndWorker(unittest.TestCase):
    def test_health_freshness_and_cached_routes(self):
        state = MetricsState(clickhouse_enabled=False)
        flask_app = create_app(state=state, health_max_age=60.0)
        test_client = flask_app.test_client()

        # Before first valid scrape -> 503
        self.assertEqual(test_client.get("/health").status_code, 503)
        self.assertEqual(test_client.get("/prometheus-metrics").status_code, 503)

        # Run single scrape via worker
        fake_router = MagicMock()
        fake_router.collect_all.return_value = _make_sample_raw_data()
        worker = ScrapeWorker(client=fake_router, collector=MetricsCollector(), state=state, interval_seconds=15)
        self.assertTrue(worker.run_once())

        # Now all endpoints return 200 without calling router again
        self.assertEqual(test_client.get("/health").status_code, 200)
        prom_resp = test_client.get("/prometheus-metrics")
        self.assertEqual(prom_resp.status_code, 200)
        self.assertIn("huawei_network_traffic_rate", prom_resp.get_data(as_text=True))
        self.assertEqual(test_client.get("/json-metrics").status_code, 200)
        topo_resp = test_client.get("/mesh-topology")
        self.assertEqual(topo_resp.status_code, 200)
        self.assertEqual(topo_resp.get_json()["online_devices"], 4)
        self.assertEqual(test_client.get("/deviceinfo").status_code, 200)

        # Router was called ONLY once (by worker), never by HTTP requests
        self.assertEqual(fake_router.collect_all.call_count, 1)

        # Exponential backoff computation
        self.assertEqual(worker._compute_sleep(0), 15.0)
        self.assertEqual(worker._compute_sleep(1), 15.0)
        self.assertEqual(worker._compute_sleep(2), 30.0)
        self.assertEqual(worker._compute_sleep(3), 60.0)
        self.assertEqual(worker._compute_sleep(10), 240.0)

        # Stale snapshot must NOT serve frozen traffic metrics (returns 503 with scrape_success 0)
        state._last_success_ts = 1.0
        stale_prom = test_client.get("/prometheus-metrics")
        self.assertEqual(stale_prom.status_code, 503)
        stale_body = stale_prom.get_data(as_text=True)
        self.assertIn("huawei_exporter_scrape_success 0", stale_body)
        self.assertNotIn("huawei_network_traffic_rate", stale_body)


class TestRouterCpuMemoryMultiNode(unittest.TestCase):
    @staticmethod
    def _sample_processstatus(total_cpu=17, total_mem=61):
        return [
            {"Name": "Total", "Icon": "", "CpuUsage": total_cpu, "MemUsage": total_mem},
            {"Name": "系统关键进程", "Icon": "system", "CpuUsage": total_cpu, "MemUsage": 47},
            {"Name": "WiFi系统进程", "Icon": "wifi", "CpuUsage": 0, "MemUsage": 3},
            {"Name": "DNS域名解析进程", "Icon": "dns", "CpuUsage": 0, "MemUsage": 4},
            {"Name": "Hilink智联管理进程", "Icon": "hilink", "CpuUsage": 0, "MemUsage": 0},
            {"Name": "智能开放平台进程", "Icon": "smarthome", "CpuUsage": 0, "MemUsage": 1},
            {"Name": "Web服务进程", "Icon": "webservice", "CpuUsage": 0, "MemUsage": 4},
            {"Name": "系统时间同步进程", "Icon": "sntp", "CpuUsage": 0, "MemUsage": 2},
        ]

    def test_parse_process_status_total_and_ascii_subsystems(self):
        nodes_raw = [
            {
                "device_name": "HUAWEI WiFi AX3 Pro",
                "mac": "00:00:00:00:00:01",
                "is_main": True,
                "processes": self._sample_processstatus(17, 61)
                + [{"Name": "Clamped", "Icon": "extra", "CpuUsage": 150, "MemUsage": -5}],
            },
            {
                "device_name": "HUAWEI-AX3S",
                "mac": "BB:BB:BB:BB:BB:01",
                "is_main": False,
                "processes": self._sample_processstatus(3, 39),
            },
        ]
        prom_records, summaries = parse_process_status(nodes_raw)
        self.assertEqual(len(summaries), 2)
        self.assertEqual(summaries[0]["mesh_node"], "HUAWEI WiFi AX3 Pro")
        self.assertEqual(summaries[0]["cpu_percent"], 17.0)
        self.assertEqual(summaries[0]["memory_percent"], 61.0)
        self.assertEqual(summaries[1]["mesh_node"], "HUAWEI-AX3S")
        self.assertEqual(summaries[1]["role"], "satellite")
        self.assertEqual(summaries[1]["memory_percent"], 39.0)

        # Ensure all subsystem labels are pure ASCII (no Chinese Name leakage)
        for rec in prom_records:
            self.assertTrue(rec["subsystem"].isascii())
        clamped = next(r for r in prom_records if r["subsystem"] == "extra")
        self.assertEqual(clamped["cpu_percent"], 100.0)
        self.assertEqual(clamped["memory_percent"], 0.0)

    def test_collect_process_status_multi_node_cache_and_satellite_isolation(self):
        primary = HuaweiClient(host="192.168.3.1", user="admin", password="pwd", session=MagicMock())
        devlist = [
            {"URL": "http://192.168.3.1", "IsMainDevice": True, "MACAddress": "00:00:00:00:00:01", "DeviceName": "AX3 Pro"},
            {"URL": "http://192.168.3.2", "IsMainDevice": False, "MACAddress": "BB:BB:BB:BB:BB:01", "DeviceName": "AX3S-1"},
            {"URL": "http://192.168.3.3", "IsMainDevice": False, "MACAddress": "BB:BB:BB:BB:BB:02", "DeviceName": "AX3S-2"},
        ]

        primary_procs = self._sample_processstatus(12, 58)
        sat1_procs = self._sample_processstatus(2, 39)

        sat1_client = MagicMock()
        sat1_client.get_optional_json.return_value = sat1_procs
        sat2_client = MagicMock()
        sat2_client.get_optional_json.side_effect = RuntimeError("satellite offline")

        def _fake_opt_json(path, default):
            if path == "/api/system/diagnose_crash_devlist":
                return devlist
            if path == "/api/system/processstatus":
                return primary_procs
            return default

        created_clients = {"http://192.168.3.2": sat1_client, "http://192.168.3.3": sat2_client}

        with patch.object(primary, "get_optional_json", side_effect=_fake_opt_json):
            with patch("services.Huawei.HuaweiClient", side_effect=lambda host, **kw: created_clients[host]) as cls_mock:
                res1 = primary.collect_process_status({"FriendlyName": "AX3 Pro"})
                self.assertEqual([r["device_name"] for r in res1], ["AX3 Pro", "AX3S-1"])
                self.assertEqual(cls_mock.call_count, 2)

                # Second scrape reuses cached satellite clients without recreating them
                res2 = primary.collect_process_status({"FriendlyName": "AX3 Pro"})
                self.assertEqual([r["device_name"] for r in res2], ["AX3 Pro", "AX3S-1"])
                self.assertEqual(cls_mock.call_count, 2)

    def test_collect_process_status_fallback_when_devlist_unavailable(self):
        primary = HuaweiClient(host="192.168.3.1", user="admin", password="pwd", session=MagicMock())
        primary_procs = self._sample_processstatus(9, 55)

        def _fake_opt_json(path, default):
            if path == "/api/system/diagnose_crash_devlist":
                return None
            if path == "/api/system/processstatus":
                return primary_procs
            return default

        with patch.object(primary, "get_optional_json", side_effect=_fake_opt_json):
            res = primary.collect_process_status({"FriendlyName": "AX3 Pro"})
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["device_name"], "AX3 Pro")
            self.assertTrue(res[0]["is_main"])

    def test_prometheus_clickhouse_and_topology_emit_cpu_memory(self):
        raw = _make_sample_raw_data()
        raw["process_status"] = [
            {
                "device_name": "HUAWEI WiFi AX3 Pro",
                "mac": "00:00:00:00:00:01",
                "is_main": True,
                "processes": self._sample_processstatus(21, 62),
            },
            {
                "device_name": "HUAWEI-AX3S",
                "mac": "BB:BB:BB:BB:BB:01",
                "is_main": False,
                "processes": self._sample_processstatus(4, 38),
            },
        ]
        collector = MetricsCollector()
        snap = collector.process_scrape(raw, now_ts=2000.0)
        prom = snap["prometheus_text"]

        self.assertIn(
            'huawei_router_cpu_usage_percent{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", is_main="true", subsystem="total"} 21.0',
            prom,
        )
        self.assertIn(
            'huawei_router_memory_usage_percent{mesh_node="HUAWEI-AX3S", role="satellite", is_main="false", subsystem="total"} 38.0',
            prom,
        )
        self.assertIn(
            'huawei_router_memory_usage_percent{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", is_main="true", subsystem="wifi"} 3.0',
            prom,
        )

        # ClickHouse keeps exact (timestamp, host, data) schema with zero extra rows;
        # router_resources lives inside the Wan row so client queries are unaffected.
        wan_row = next(r for r in snap["clickhouse_rows"] if r["host"] == "Wan")
        wan_data = json.loads(wan_row["data"])
        self.assertEqual(len(wan_data["router_resources"]), 2)
        self.assertEqual(wan_data["router_resources"][1]["memory_percent"], 38.0)

        # Mesh topology nodes enriched with current CPU/RAM
        nodes_by_name = {n["name"]: n for n in snap["mesh_topology"]["nodes"]}
        self.assertEqual(nodes_by_name["HUAWEI WiFi AX3 Pro"]["cpu_percent"], 21.0)
        self.assertEqual(nodes_by_name["HUAWEI-AX3S"]["memory_percent"], 38.0)


class TestExtendedNodeTelemetryTask231(unittest.TestCase):
    def test_parse_node_telemetry_eth_wifi_uptime_firmware(self):
        nodes_raw = [
            {
                "device_name": "HUAWEI WiFi AX3 Pro",
                "mac": "00:00:00:00:00:01",
                "is_main": True,
                "deviceinfo": {"FriendlyName": "HUAWEI WiFi AX3 Pro", "SoftwareVersion": "2.1.0.202", "UpTime": 90000},
                "eth_ports": [
                    {"PortName": "1", "Status": 1, "Speed": 1000},
                    {"PortName": "2", "Status": 1, "Speed": 100},
                    {"PortName": "3", "Status": 0, "Speed": 0},
                ],
                "wifi_radios": [
                    {"band": "2.4GHz", "enable": 1, "channel": 11, "bandwidth": "20", "tx_power": 100},
                    {"band": "5GHz", "enable": 1, "channel": 149, "bandwidth": "20/40/80", "tx_power": 100},
                ],
                "online_state": {"current_version": "2.1.0.202", "latest_version": "2.1.0.202"},
            },
            {
                "device_name": "HUAWEI-AX3S",
                "mac": "BB:BB:BB:BB:BB:01",
                "is_main": False,
                "deviceinfo": {"FriendlyName": "HUAWEI WiFi AX3S", "SoftwareVersion": "3.0.0.43", "UpTime": 500000},
                "eth_ports": [{"PortName": "1", "Status": 0, "Speed": 0}],
                "wifi_radios": [{"band": "5GHz", "enable": 1, "channel": 149, "bandwidth": "20/40/80", "tx_power": 80}],
                "online_state": {"current_version": "3.0.0.43", "latest_version": "3.0.0.50"},
            },
        ]
        parsed = parse_node_telemetry(nodes_raw)
        self.assertEqual(len(parsed["eth_ports"]), 4)
        self.assertEqual(parsed["eth_ports"][0]["speed_mbps"], 1000)
        self.assertEqual(parsed["eth_ports"][1]["speed_mbps"], 100)
        self.assertEqual(len(parsed["node_uptimes"]), 2)
        self.assertEqual(parsed["node_uptimes"][1]["uptime_seconds"], 500000)

        bw_5g = next(r for r in parsed["wifi_radios"] if r["mesh_node"] == "HUAWEI WiFi AX3 Pro" and r["band"] == "5GHz")
        self.assertEqual(bw_5g["bandwidth_mhz"], 80)
        self.assertEqual(bw_5g["channel"], 149)

        fw_map = {f["mesh_node"]: f["update_available"] for f in parsed["firmware_states"]}
        self.assertEqual(fw_map["HUAWEI WiFi AX3 Pro"], 0)
        self.assertEqual(fw_map["HUAWEI-AX3S"], 1)

    def test_prometheus_and_clickhouse_emit_task231_metrics(self):
        raw = _make_sample_raw_data()
        raw["hosts"][0]["IsGuest"] = True
        raw["wandetect"]["IPv6ConnectionStatus"] = "Connected"
        raw["wandetect"]["IPv6AddressingType"] = "DHCPv6"
        raw["node_telemetry"] = [
            {
                "device_name": "HUAWEI WiFi AX3 Pro",
                "mac": "00:00:00:00:00:01",
                "is_main": True,
                "processes": [{"Name": "Total", "Icon": "", "CpuUsage": 15, "MemUsage": 60}],
                "deviceinfo": {"FriendlyName": "HUAWEI WiFi AX3 Pro", "SoftwareVersion": "2.1.0.202", "UpTime": 123456},
                "eth_ports": [{"PortName": "1", "Status": 1, "Speed": 1000}],
                "wifi_radios": [{"band": "5GHz", "enable": 1, "channel": 149, "bandwidth": "20/40/80", "tx_power": 100}],
                "online_state": {"current_version": "2.1.0.202", "latest_version": "2.1.0.202"},
            },
            {
                "device_name": "HUAWEI-AX3S",
                "mac": "BB:BB:BB:BB:BB:01",
                "is_main": False,
                "processes": [{"Name": "Total", "Icon": "", "CpuUsage": 4, "MemUsage": 39}],
                "deviceinfo": {"FriendlyName": "HUAWEI WiFi AX3S", "SoftwareVersion": "3.0.0.43", "UpTime": 593350},
                "eth_ports": [{"PortName": "1", "Status": 0, "Speed": 0}],
                "wifi_radios": [{"band": "2.4GHz", "enable": 1, "channel": 11, "bandwidth": "20", "tx_power": 100}],
                "online_state": {"current_version": "3.0.0.43", "latest_version": "3.0.0.99"},
            },
        ]
        collector = MetricsCollector()
        snap = collector.process_scrape(raw, now_ts=3000.0)
        prom = snap["prometheus_text"]

        self.assertIn("huawei_devices_guest_online_total 1", prom)
        self.assertIn('huawei_wan_ipv6_status{addressing_type="DHCPv6"} 1', prom)
        self.assertIn('huawei_mesh_node_uptime_seconds{mesh_node="HUAWEI-AX3S", role="satellite", model="HUAWEI WiFi AX3S", firmware="3.0.0.43"} 593350', prom)
        self.assertIn('huawei_eth_port_status{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", port="1"} 1', prom)
        self.assertIn('huawei_eth_port_speed_mbps{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", port="1"} 1000', prom)
        self.assertIn('huawei_wifi_radio_channel{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", band="5GHz", bandwidth="20/40/80"} 149', prom)
        self.assertIn('huawei_wifi_radio_bandwidth_mhz{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", band="5GHz"} 80', prom)
        self.assertIn('huawei_wifi_radio_tx_power_percent{mesh_node="HUAWEI WiFi AX3 Pro", role="primary", band="5GHz"} 100.0', prom)
        self.assertIn('huawei_router_firmware_update_available{mesh_node="HUAWEI-AX3S", role="satellite", current_version="3.0.0.43", latest_version="3.0.0.99"} 1', prom)

        wan_row = next(r for r in snap["clickhouse_rows"] if r["host"] == "Wan")
        wan_data = json.loads(wan_row["data"])
        self.assertEqual(wan_data["wan_ipv6_up"], 1)
        self.assertEqual(wan_data["guest_devices_online"], 1)
        self.assertEqual(wan_data["router_resources"][1]["uptime_seconds"], 593350)
        self.assertEqual(wan_data["router_resources"][0]["eth_ports"][0]["speed_mbps"], 1000)

    def test_online_state_ttl_cache_avoids_redundant_calls(self):
        client = HuaweiClient(host="192.168.3.1", user="admin", password="pwd", session=MagicMock())
        client._firmware_check_interval = 600.0
        with patch.object(
            client,
            "get_optional_json",
            return_value={"CurrentVersion": "2.1.0.202", "Version": "2.1.0.202", "UpdateState": 17},
        ) as opt_mock:
            r1 = client._collect_cached_online_state(client, "http://192.168.3.1", now_mono=100.0)
            r2 = client._collect_cached_online_state(client, "http://192.168.3.1", now_mono=200.0)
            r3 = client._collect_cached_online_state(client, "http://192.168.3.1", now_mono=750.0)
            self.assertEqual(r1["current_version"], "2.1.0.202")
            self.assertEqual(r2["current_version"], "2.1.0.202")
            self.assertEqual(r3["current_version"], "2.1.0.202")
            self.assertEqual(opt_mock.call_count, 2)

    def test_satellite_client_uses_uprate_downrate_when_counters_frozen(self):
        """Regression test for Task #232: satellite clients integrate live UpRate/DownRate (KB/s)."""
        collector = MetricsCollector()
        dt = datetime.datetime(2026, 12, 29, 19, 30, 0, tzinfo=datetime.timezone.utc)

        def _raw(up_rate, down_rate):
            raw = _make_sample_raw_data("1000", "2000", tx_sat="4347528", rx_sat="266404")
            cam = next(h for h in raw["hosts"] if h["ID"] == "host-sat-cam")
            cam["UpRate"] = up_rate
            cam["DownRate"] = down_rate
            return raw

        def _cam(snap):
            return next(r["data"] for r in snap["json_metrics"] if r["host"] == "OutdoorCam")

        # Tick 1 (t=1000): immediate rate in Kbps, interval=0, continuous base anchored at frozen TxKBytes/RxKBytes
        s1 = collector.process_scrape(_raw(220, 3), now_ts=1000.0, now_dt=dt)
        c1 = _cam(s1)
        self.assertEqual(c1["mesh_node"], "HUAWEI-AX3S")
        self.assertAlmostEqual(c1["tx_rate_kbps"], 1760.0)
        self.assertAlmostEqual(c1["rx_rate_kbps"], 24.0)
        self.assertEqual(c1["tx_interval_traffic_kb"], 0.0)
        self.assertEqual(c1["rx_interval_traffic_kb"], 0.0)
        self.assertAlmostEqual(c1["tx_total_accumulated_kb"], 4347528.0)
        self.assertAlmostEqual(c1["rx_total_accumulated_kb"], 266404.0)

        # Tick 2 (t=1015, +15s): integrates 220*15=3300 KB tx and 3*15=45 KB rx onto continuous base
        s2 = collector.process_scrape(_raw(220, 3), now_ts=1015.0, now_dt=dt)
        c2 = _cam(s2)
        self.assertAlmostEqual(c2["tx_rate_kbps"], 1760.0)
        self.assertAlmostEqual(c2["rx_rate_kbps"], 24.0)
        self.assertAlmostEqual(c2["tx_interval_traffic_kb"], 3300.0)
        self.assertAlmostEqual(c2["rx_interval_traffic_kb"], 45.0)
        self.assertAlmostEqual(c2["tx_total_accumulated_kb"], 4347528.0 + 3300.0)
        self.assertAlmostEqual(c2["rx_total_accumulated_kb"], 266404.0 + 45.0)

        # Satellite node itself (IsSlave=True) stays at 0 (no double-counting children)
        sat_node = next(r["data"] for r in s2["json_metrics"] if r["host"] == "HUAWEI-AX3S")
        self.assertEqual(sat_node["tx_rate_kbps"], 0.0)
        self.assertEqual(sat_node["tx_interval_traffic_kb"], 0.0)

        # Tick 3 (t=1030, idle): drops to 0 rate, keeps monotonic total_kb
        s3 = collector.process_scrape(_raw(0, 0), now_ts=1030.0, now_dt=dt)
        c3 = _cam(s3)
        self.assertEqual(c3["tx_rate_kbps"], 0.0)
        self.assertEqual(c3["tx_interval_traffic_kb"], 0.0)
        self.assertAlmostEqual(c3["tx_total_accumulated_kb"], 4347528.0 + 3300.0)
        self.assertAlmostEqual(c3["rx_total_accumulated_kb"], 266404.0 + 45.0)

    def test_satellite_roaming_primary_and_back_no_spikes(self):
        """Roaming primary -> satellite -> primary -> satellite keeps one continuous counter without spikes."""
        collector = MetricsCollector()
        dt = datetime.datetime(2026, 12, 29, 19, 30, 0, tzinfo=datetime.timezone.utc)

        def _make_roam(on_satellite: bool, tx_kb: str, up_rate: int):
            raw = _make_sample_raw_data()
            if not on_satellite:
                raw["topology"][1]["ConnectedDevices"] = []
                raw["topology"].append(
                    {"MACAddress": "CC:CC:CC:CC:CC:01", "Active": True, "HiLinkType": "None", "ConnectedDevices": []}
                )
            cam = next(h for h in raw["hosts"] if h["ID"] == "host-sat-cam")
            cam["TxKBytes"] = tx_kb
            cam["RxKBytes"] = "100"
            cam["UpRate"] = up_rate
            cam["DownRate"] = 0
            return raw

        def _cam(snap):
            return next(r["data"] for r in snap["json_metrics"] if r["host"] == "OutdoorCam")

        # Primary baseline + flush (+300 KB in 30s -> 80 Kbps)
        collector.process_scrape(_make_roam(False, "1000", 0), now_ts=1000.0, now_dt=dt)
        p2 = _cam(collector.process_scrape(_make_roam(False, "1300", 0), now_ts=1030.0, now_dt=dt))
        self.assertAlmostEqual(p2["tx_rate_kbps"], 80.0)
        self.assertAlmostEqual(p2["tx_interval_traffic_kb"], 300.0)
        self.assertAlmostEqual(p2["tx_total_accumulated_kb"], 1300.0)

        # Roam to satellite: TxKBytes frozen at 1300, UpRate=100 KB/s (800 Kbps)
        sat1 = _cam(collector.process_scrape(_make_roam(True, "1300", 100), now_ts=1045.0, now_dt=dt))
        self.assertAlmostEqual(sat1["tx_rate_kbps"], 800.0)
        self.assertEqual(sat1["tx_interval_traffic_kb"], 0.0)
        self.assertAlmostEqual(sat1["tx_total_accumulated_kb"], 1300.0)

        sat2 = _cam(collector.process_scrape(_make_roam(True, "1300", 100), now_ts=1060.0, now_dt=dt))
        self.assertAlmostEqual(sat2["tx_interval_traffic_kb"], 1500.0)
        self.assertAlmostEqual(sat2["tx_total_accumulated_kb"], 2800.0)

        # Roam back to primary: continuous counter preserves +1500 KB satellite offset without drop
        back1 = _cam(collector.process_scrape(_make_roam(False, "1300", 0), now_ts=1075.0, now_dt=dt))
        self.assertEqual(back1["tx_interval_traffic_kb"], 0.0)
        self.assertAlmostEqual(back1["tx_total_accumulated_kb"], 2800.0)
        back2 = _cam(collector.process_scrape(_make_roam(False, "1450", 0), now_ts=1090.0, now_dt=dt))
        self.assertAlmostEqual(back2["tx_interval_traffic_kb"], 150.0)
        self.assertAlmostEqual(back2["tx_rate_kbps"], 80.0)
        self.assertAlmostEqual(back2["tx_total_accumulated_kb"], 2950.0)

        # Roam back to satellite 1 hour later: continuous total preserved at 2950.0, interval=0 (no 3600s spike!)
        sat3 = _cam(collector.process_scrape(_make_roam(True, "1450", 50), now_ts=4690.0, now_dt=dt))
        self.assertAlmostEqual(sat3["tx_rate_kbps"], 400.0)
        self.assertEqual(sat3["tx_interval_traffic_kb"], 0.0)
        self.assertAlmostEqual(sat3["tx_total_accumulated_kb"], 2950.0)

        sat4 = _cam(collector.process_scrape(_make_roam(True, "1450", 50), now_ts=4705.0, now_dt=dt))
        self.assertAlmostEqual(sat4["tx_interval_traffic_kb"], 750.0)
        self.assertAlmostEqual(sat4["tx_total_accumulated_kb"], 3700.0)

    def test_satellite_gap_beyond_max_delta_does_not_spike(self):
        collector = MetricsCollector(idle_timeout_seconds=65.0)
        dt = datetime.datetime(2026, 12, 29, 19, 30, 0, tzinfo=datetime.timezone.utc)

        raw = _make_sample_raw_data(tx_sat="500", rx_sat="800")
        cam = next(h for h in raw["hosts"] if h["ID"] == "host-sat-cam")
        cam["UpRate"] = 100
        cam["DownRate"] = 20

        collector.process_scrape(raw, now_ts=1000.0, now_dt=dt)
        s2 = collector.process_scrape(raw, now_ts=1015.0, now_dt=dt)
        c2 = next(r["data"] for r in s2["json_metrics"] if r["host"] == "OutdoorCam")
        self.assertAlmostEqual(c2["tx_total_accumulated_kb"], 2000.0)

        # 300s scraper outage (> max_rate_delta_seconds=120s): rate emitted, interval=0, no 30,000 KB spike
        s3 = collector.process_scrape(raw, now_ts=1315.0, now_dt=dt)
        c3 = next(r["data"] for r in s3["json_metrics"] if r["host"] == "OutdoorCam")
        self.assertAlmostEqual(c3["tx_rate_kbps"], 800.0)
        self.assertEqual(c3["tx_interval_traffic_kb"], 0.0)
        self.assertAlmostEqual(c3["tx_total_accumulated_kb"], 2000.0)

    def test_subinterval_rate_polling_captures_short_bursts_accurately(self):
        """3s sub-polls between 15s full scrapes capture short bursts without missing or over-projecting them."""
        collector = MetricsCollector()
        dt = datetime.datetime(2026, 12, 29, 20, 0, 0, tzinfo=datetime.timezone.utc)

        def _make_tick(sat_up, sat_dn, wan_up, wan_dn):
            raw = _make_sample_raw_data(tx_sat="1000", rx_sat="2000")
            cam = next(h for h in raw["hosts"] if h["ID"] == "host-sat-cam")
            cam["UpRate"] = sat_up
            cam["DownRate"] = sat_dn
            raw["wan"]["UpBandwidth"] = wan_up
            raw["wan"]["DownBandwidth"] = wan_dn
            return raw

        # Full scrape at t=1000 (quiet)
        collector.process_scrape(_make_tick(0, 0, 0, 0), now_ts=1000.0, now_dt=dt)

        # Sub-polls every 3s: a single 3s burst at t=1003 (300 KB/s sat upload, 1000 KB/s WAN download), then idle
        collector.accumulate_rate_sample(**{"hosts": _make_tick(300, 0, 0, 1000)["hosts"], "wan": _make_tick(300, 0, 0, 1000)["wan"], "now_ts": 1003.0})
        collector.accumulate_rate_sample(**{"hosts": _make_tick(0, 0, 0, 0)["hosts"], "wan": _make_tick(0, 0, 0, 0)["wan"], "now_ts": 1006.0})
        collector.accumulate_rate_sample(**{"hosts": _make_tick(0, 0, 0, 0)["hosts"], "wan": _make_tick(0, 0, 0, 0)["wan"], "now_ts": 1009.0})
        collector.accumulate_rate_sample(**{"hosts": _make_tick(0, 0, 0, 0)["hosts"], "wan": _make_tick(0, 0, 0, 0)["wan"], "now_ts": 1012.0})

        # Full scrape at t=1015 (idle at t=1015, yet the 3s burst at t=1003 is fully preserved!)
        snap = collector.process_scrape(_make_tick(0, 0, 0, 0), now_ts=1015.0, now_dt=dt)
        cam = next(r["data"] for r in snap["json_metrics"] if r["host"] == "OutdoorCam")
        wan = next(r["data"] for r in snap["json_metrics"] if r["host"] == "Wan")

        # 300 KB/s * 3s = 900 KB exact (avg over 15s = 60 KB/s = 480 Kbps)
        self.assertAlmostEqual(cam["tx_interval_traffic_kb"], 900.0)
        self.assertAlmostEqual(cam["tx_rate_kbps"], 480.0)
        self.assertAlmostEqual(cam["tx_total_accumulated_kb"], 1900.0)

        # WAN: 1000 KB/s * 3s = 3000 KB exact (avg over 15s = 200 KB/s = 1600 Kbps)
        self.assertAlmostEqual(wan["rx_interval_traffic_kb"], 3000.0)
        self.assertAlmostEqual(wan["rx_rate_kbps"], 1600.0)
        self.assertAlmostEqual(wan["rx_total_accumulated_kb"], 3000.0)

        # ScrapeWorker.run_rate_poll_once isolates errors without breaking state
        fake_client = MagicMock()
        fake_client.collect_fast_rates.side_effect = RuntimeError("transient timeout")
        worker = ScrapeWorker(
            client=fake_client,
            collector=collector,
            state=MetricsState(),
            interval_seconds=15,
            rate_poll_interval_seconds=3.0,
        )
        self.assertFalse(worker.run_rate_poll_once())

    def test_uniform_client_wan_traffic_excludes_primary_lan_and_tracks_all_nodes(self):
        """Regression test for Task #233: huawei_client_wan_traffic_* tracks WAN-only across primary & satellite."""
        collector = MetricsCollector()
        dt = datetime.datetime(2026, 12, 30, 9, 15, 0, tzinfo=datetime.timezone.utc)

        def _make_tick(pri_tx_kb, pri_up, pri_dn, sat_up, sat_dn):
            raw = _make_sample_raw_data(tx_primary=str(pri_tx_kb), rx_primary="2000", tx_sat="5000", rx_sat="8000")
            laptop = next(h for h in raw["hosts"] if h["ID"] == "host-primary-wifi")
            laptop["UpRate"] = pri_up
            laptop["DownRate"] = pri_dn
            cam = next(h for h in raw["hosts"] if h["ID"] == "host-sat-cam")
            cam["UpRate"] = sat_up
            cam["DownRate"] = sat_dn
            return raw

        # Full scrape t=1000: primary Laptop has heavy LAN TxKBytes growth later, zero WAN; sat Cam has WAN
        s1 = collector.process_scrape(_make_tick(1000, 0, 0, 0, 0), now_ts=1000.0, now_dt=dt)
        self.assertNotIn('huawei_client_wan_traffic_rate{host="Wan"', s1["prometheus_text"])
        self.assertNotIn('huawei_client_wan_traffic_rate{host="HUAWEI-AX3S"', s1["prometheus_text"])

        # Sub-polls at 3s: Laptop does 100 KB/s WAN download for 3s (t=1003) and heavy LAN-only TxKBytes;
        # sat Cam does 200 KB/s WAN upload for 3s (t=1006)
        t1003 = _make_tick(1600, 0, 100, 0, 0)
        collector.accumulate_rate_sample(hosts=t1003["hosts"], wan=t1003["wan"], now_ts=1003.0)
        t1006 = _make_tick(2200, 0, 0, 200, 0)
        collector.accumulate_rate_sample(hosts=t1006["hosts"], wan=t1006["wan"], now_ts=1006.0)
        t1009 = _make_tick(2800, 0, 0, 0, 0)
        collector.accumulate_rate_sample(hosts=t1009["hosts"], wan=t1009["wan"], now_ts=1009.0)
        t1012 = _make_tick(3400, 0, 0, 0, 0)
        collector.accumulate_rate_sample(hosts=t1012["hosts"], wan=t1012["wan"], now_ts=1012.0)

        # Full scrape t=1015: Laptop grew +3000 KB in TxKBytes (LAN!), 0 KB WAN upload, 300 KB WAN download
        s2 = collector.process_scrape(_make_tick(4000, 0, 0, 0, 0), now_ts=1015.0, now_dt=dt)
        laptop = next(r["data"] for r in s2["json_metrics"] if r["host"] == "Laptop" and r["data"]["interface"] == "5GHz")
        cam = next(r["data"] for r in s2["json_metrics"] if r["host"] == "OutdoorCam")

        # Hybrid total metric keeps full LAN+WAN TxKBytes (+3000 KB) on primary
        self.assertAlmostEqual(laptop["tx_interval_traffic_kb"], 3000.0)
        # Uniform WAN-only metric excludes LAN-only TxKBytes (0 KB upload) and captures 3s 100 KB/s = 300 KB download
        self.assertEqual(laptop["wan_tx_interval_traffic_kb"], 0.0)
        self.assertEqual(laptop["wan_tx_rate_kbps"], 0.0)
        self.assertAlmostEqual(laptop["wan_rx_interval_traffic_kb"], 300.0)
        self.assertAlmostEqual(laptop["wan_rx_rate_kbps"], 160.0)  # 300 / 15 * 8
        self.assertAlmostEqual(laptop["wan_rx_total_accumulated_kb"], 300.0)

        # Satellite client matches identically on both hybrid and uniform WAN metrics (200 * 3s = 600 KB)
        self.assertAlmostEqual(cam["tx_interval_traffic_kb"], 600.0)
        self.assertAlmostEqual(cam["wan_tx_interval_traffic_kb"], 600.0)
        self.assertAlmostEqual(cam["wan_tx_rate_kbps"], 320.0)  # 600 / 15 * 8
        self.assertAlmostEqual(cam["wan_tx_total_accumulated_kb"], 600.0)

        # Prometheus exposes new metric family with proper labels
        prom = s2["prometheus_text"]
        self.assertIn('huawei_client_wan_traffic_rate{host="Laptop", direction="rx", unit="Kbps", mesh_node="HUAWEI WiFi AX3 Pro", interface="5GHz"} 160.0', prom)
        self.assertIn('huawei_client_wan_traffic_sum{host="OutdoorCam", direction="tx", unit="KBytes", mesh_node="HUAWEI-AX3S", interface="2.4GHz"} 600.0', prom)

        # ClickHouse row carries wan_* keys without changing schema
        ch_laptop = next(r for r in s2["clickhouse_rows"] if r["host"] == "Laptop" and '"5GHz"' in r["data"])
        ch_data = json.loads(ch_laptop["data"])
        self.assertAlmostEqual(ch_data["wan_rx_interval_traffic_kb"], 300.0)
        self.assertEqual(ch_data["wan_tx_interval_traffic_kb"], 0.0)

    def test_uint32_wraparound_rate_spikes_are_discarded_per_tick(self):
        """Regression test for Task #234: Huawei firmware uint32 wraparound (~2,097,152 KB/s = 16.77 Gbps) is discarded."""
        collector = MetricsCollector(max_valid_rate_mbps=1000.0)
        dt = datetime.datetime(2026, 12, 30, 9, 30, 0, tzinfo=datetime.timezone.utc)

        def _make_tick(wan_up, wan_dn, sat_up=0):
            raw = _make_sample_raw_data(tx_sat="1000", rx_sat="2000")
            raw["wan"]["UpBandwidth"] = wan_up
            raw["wan"]["DownBandwidth"] = wan_dn
            cam = next(h for h in raw["hosts"] if h["ID"] == "host-sat-cam")
            cam["UpRate"] = sat_up
            cam["DownRate"] = 0
            return raw

        collector.process_scrape(_make_tick(100, 200, 50), now_ts=1000.0, now_dt=dt)
        # Sub-poll 1 (+3s): normal traffic (100 KB/s WAN up, 200 KB/s WAN down, 50 KB/s sat up)
        t1 = _make_tick(100, 200, 50)
        collector.accumulate_rate_sample(hosts=t1["hosts"], wan=t1["wan"], now_ts=1003.0)
        # Sub-poll 2 (+6s): firmware uint32 wraparound spike (~2,097,152 KB/s = 16.77 Gbps!) -> MUST be discarded!
        t2 = _make_tick(2097152, 2097152, 2097152)
        collector.accumulate_rate_sample(hosts=t2["hosts"], wan=t2["wan"], now_ts=1006.0)
        # Sub-polls 3..4 (+9s, +12s): normal traffic resumes
        t3 = _make_tick(100, 200, 50)
        collector.accumulate_rate_sample(hosts=t3["hosts"], wan=t3["wan"], now_ts=1009.0)
        collector.accumulate_rate_sample(hosts=t3["hosts"], wan=t3["wan"], now_ts=1012.0)

        snap = collector.process_scrape(_make_tick(100, 200, 50), now_ts=1015.0, now_dt=dt)
        wan = next(r["data"] for r in snap["json_metrics"] if r["host"] == "Wan")
        cam = next(r["data"] for r in snap["json_metrics"] if r["host"] == "OutdoorCam")

        # Only the 4 valid 3s ticks (12s total) contributed: 100*12=1200 KB up, 200*12=2400 KB down (NO +6.7 GiB spike!)
        self.assertAlmostEqual(wan["tx_interval_traffic_kb"], 1200.0)
        self.assertAlmostEqual(wan["rx_interval_traffic_kb"], 2400.0)
        self.assertLess(wan["tx_rate_kbps"], 1000.0)  # 1200/15*8 = 640 Kbps, NOT 3.77 Gbps!
        self.assertAlmostEqual(wan["tx_total_accumulated_kb"], 1200.0)

        # Satellite and uniform client-WAN metrics also discarded the wraparound tick
        self.assertAlmostEqual(cam["tx_interval_traffic_kb"], 600.0)
        self.assertAlmostEqual(cam["wan_tx_interval_traffic_kb"], 600.0)


if __name__ == "__main__":
    unittest.main()
