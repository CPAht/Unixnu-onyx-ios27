import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DevicePortPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = tomllib.loads((ROOT / "board.toml").read_text(encoding="utf-8"))
        cls.dts = (ROOT / "dts/onyx-bringup.dts").read_text(encoding="utf-8")

    def test_the_example_gate_is_off_because_this_is_the_device_port(self):
        """Example = true is for a copy of the template, not for this repository.

        The upstream guard refuses every build path while it is true
        (scripts/unixnu/config.py refuse_example) and scripts/check-inputs.py
        reports board.example as an error, so leaving it on would keep the
        official pipeline unable to run on a repository that is a real port.
        """
        self.assertIs(self.board["board"]["example"], False)
        self.assertIn("reg = <0x8 0xc0000000 0x3 0x2a6e7000>;", self.dts,
                      "the DTS carries the device-verified DRAM window from docs/stage1-memmap-correlation.json; "
                      "revert to a placeholder only if that correlation is withdrawn")

    def test_menu_payload_enables_tools_without_guessing_private_inputs(self):
        self.assertIs(self.board["payload"].get("tools"), True)
        self.assertEqual(self.board["package"]["unixnu"], "../UniXNU")
        self.assertEqual(self.board["payload"]["adt"]["unique_chip_id"], "required")
        bootimg = self.board.get("bootimg", {})
        self.assertNotIn("dtb", bootimg)
        self.assertNotIn("firmware_dtb", bootimg)


if __name__ == "__main__":
    unittest.main()


class KernelPatchSeriesOrderTests(unittest.TestCase):
    board = tomllib.loads((ROOT / "board.toml").read_text(encoding="utf-8"))

    """The device series must run before the os series.

    The os profile's zzz-boot-progress.patch is authored against the
    SHENG-shifted bsd/kern/bsd_init.c: its :773 hunk context is the
    XNU_SHENG_PMGR block that sheng-platform-power.patch inserts. With the
    stock ordering (device last) git apply rejects zzz and every kernel
    build dies in patches.prepare().
    """

    def test_device_series_runs_before_os_series(self):
        series = self.board["kernel"]["patch_series"]
        self.assertEqual(
            series,
            ["arch:patches/xnu/series", "soc:patches/xnu/series",
             "device:patches/xnu/series", "os:patches/xnu/series"],
            "device series must precede the os series or zzz-boot-progress cannot apply")

    def test_sheng_platform_power_is_vendored_byte_identical(self):
        import hashlib
        vendored = ROOT / "patches/xnu/sheng-platform-power.patch"
        upstream = ROOT / "../UniXNU/patches/xnu/sheng-platform-power.patch"
        self.assertTrue(vendored.is_file(), "patches/xnu/series needs sheng-platform-power.patch")
        self.assertEqual(
            hashlib.sha256(vendored.read_bytes()).hexdigest(),
            hashlib.sha256(upstream.read_bytes()).hexdigest(),
            "vendored sheng patch drifted from upstream UniXNU/patches/xnu")

    def test_series_first_entry_is_the_sheng_patch(self):
        lines = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertEqual(lines[0], "sheng-platform-power.patch")

    def test_native_hook_defaults_patch_is_in_the_series(self):
        # Xcode 26.2 ld-prime rejects weak undefined symbols in -static kernel
        # links; the patch carries weak default definitions for the seven hooks
        # ArmCpu probes with weak_import (see the patch header).
        lines = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertIn("native-hook-defaults.patch", lines)
        patch = (ROOT / "patches/xnu/native-hook-defaults.patch").read_text(encoding="utf-8")
        self.assertIn("osfmk/kern/native_hook_defaults.c", patch)
        self.assertIn("arm64_platform_sleep_hook", patch)
        self.assertIn("__attribute__((weak))", patch)

    def test_sheng_block_is_compile_time_dead_in_onyx_defconfig(self):
        text = (ROOT / "configs/onyx_defconfig").read_text()
        self.assertNotIn("XNU_SHENG_PMGR", text,
                         "sheng must stay undefined on onyx: the vendored patch exists "
                         "to satisfy zzz context, not to enable sheng platform code")
