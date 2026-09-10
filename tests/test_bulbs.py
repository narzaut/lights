import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import call, Mock, patch

try:
    import tinytuya
except ModuleNotFoundError:
    tinytuya = types.ModuleType("tinytuya")
    tinytuya.BulbDevice = object
    tinytuya.deviceScan = object
    sys.modules["tinytuya"] = tinytuya

from bulbs import BulbController


class ProbeIpTests(unittest.TestCase):
    @patch("bulbs.tinytuya.BulbDevice")
    def test_probe_tries_configured_version_then_fallbacks(self, bulb_device):
        attempted = []
        devices = []

        def make_device(**kwargs):
            attempted.append(kwargs["version"])
            device = Mock()
            devices.append(device)
            device.status.return_value = (
                {"dps": {"20": True}}
                if kwargs["version"] == 3.4
                else {"Error": "key or version error", "Err": "914"}
            )
            return device

        bulb_device.side_effect = make_device
        controller = BulbController.__new__(BulbController)

        version = controller._probe_ip(
            "192.168.1.224",
            {"id": "bulb-1", "key": "local-key", "version": "3.2"},
        )

        self.assertEqual(3.4, version)
        self.assertEqual([3.2, 3.5, 3.4], attempted)
        for device in devices:
            device.set_socketRetryLimit.assert_called_once_with(1)


class RediscoverTests(unittest.TestCase):
    def test_repairs_versions_and_scans_configured_and_local_subnets(self):
        devices = [
            {
                "id": "bulb-1",
                "key": "key-1",
                "ip": "192.168.1.224",
                "version": "3.3",
            },
            {
                "id": "bulb-2",
                "key": "key-2",
                "ip": "192.168.1.52",
                "version": "3.5",
            },
            {"id": "bulb-3", "key": "key-3", "ip": "", "version": ""},
        ]

        def probe(ip, device):
            working = {
                ("bulb-1", "192.168.1.224"): 3.4,
                ("bulb-2", "192.168.1.52"): 3.5,
                ("bulb-3", "192.168.1.99"): 3.3,
            }
            return working.get((device["id"], ip))

        with tempfile.TemporaryDirectory() as tmpdir:
            devices_file = Path(tmpdir) / "devices.json"
            devices_file.write_text(json.dumps(devices))
            controller = BulbController.__new__(BulbController)

            with (
                patch("bulbs.DEVICES_FILE", devices_file),
                patch.object(controller, "_local_prefix", return_value="192.168.65"),
                patch.object(controller, "_probe_ip", side_effect=probe),
                patch.object(
                    controller,
                    "_scan_port_6668",
                    side_effect=lambda prefix: (
                        ["192.168.1.224", "192.168.1.52", "192.168.1.99"]
                        if prefix == "192.168.1"
                        else []
                    ),
                ) as scan,
                patch("bulbs.tinytuya.deviceScan", return_value={}),
            ):
                controller._rediscover()

            repaired = json.loads(devices_file.read_text())

        self.assertEqual(
            [call("192.168.1"), call("192.168.65")],
            scan.call_args_list,
        )
        self.assertEqual("3.4", repaired[0]["version"])
        self.assertEqual("3.5", repaired[1]["version"])
        self.assertEqual("192.168.1.99", repaired[2]["ip"])
        self.assertEqual("3.3", repaired[2]["version"])

    def test_reconnect_syncs_cloud_before_discovery(self):
        controller = BulbController.__new__(BulbController)
        controller.scanning = True
        calls = []

        with (
            patch.object(controller, "cloud_sync", side_effect=lambda: calls.append("cloud")),
            patch.object(controller, "_rediscover", side_effect=lambda: calls.append("discover")),
            patch.object(controller, "_reload", side_effect=lambda: calls.append("reload")),
        ):
            controller.reconnect()

        self.assertEqual(["cloud", "discover", "reload"], calls)
        self.assertFalse(controller.scanning)


if __name__ == "__main__":
    unittest.main()
