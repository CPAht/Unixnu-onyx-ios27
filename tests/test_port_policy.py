import re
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
        # The placeholder is gone on purpose: the DTS now carries the boot window the phone
        # measured (0xA00000000 + 8 GiB), one contiguous range because the ADT generator takes
        # exactly one. What must not come back is a second range or an invented one -- that is
        # scripts/selfcheck.py device-facts/platform-identity, asserted here in the cheap form.
        self.assertNotIn("reg = <0 0 0 0>;", self.dts, "the placeholder must stay deleted")
        memory = re.search(r"memory@([0-9a-fA-F]+) \{(.*?)\n    \};", self.dts, re.S)
        self.assertIsNotNone(memory, "the board DTS must describe DRAM")
        self.assertEqual(memory.group(1).lower(), "a00000000")
        cells = re.findall(r"0x[0-9a-fA-F]+", memory.group(2).split("reg =", 1)[-1])
        self.assertEqual(len(cells), 4, "one window: four cells, not a list")
        self.assertEqual(int(self.board["payload"]["dram_size"], 0),
                         (int(cells[2], 16) << 32) | int(cells[3], 16),
                         "board.toml pins the same window size the DTS declares")

    def test_menu_payload_enables_tools_without_guessing_private_inputs(self):
        self.assertIs(self.board["payload"].get("tools"), True)
        self.assertEqual(self.board["package"]["unixnu"], "../UniXNU")
        self.assertEqual(self.board["payload"]["adt"]["unique_chip_id"], "required")
    def test_bootimg_dtb_is_the_live_tree_the_preflight_builds(self):
        """The firmware FDT is a measured input, not a guess and not the ADT tree."""
        bootimg = self.board.get("bootimg", {})
        self.assertEqual(bootimg.get("dtb"), "build/boot-fdt/onyx-boot-fdt.dtb")
        self.assertNotIn("firmware_dtb", bootimg)
        preflight = self.board["firmware"]["preflight"]
        self.assertIn("device:scripts/build-boot-fdt.py", preflight)
        builder = (ROOT / "scripts/build-boot-fdt.py").read_text()
        # The builder must reject the trees that are known to fail on hardware.
        self.assertIn("inputs/device-facts", builder)
        self.assertIn("dt2dts.py", builder)
        self.assertIn("return to fastboot", builder, "the kebab finding is the reason for this input")
        self.assertIn("ramdisk_compression", self.board["bootimg"]["image"])


if __name__ == "__main__":
    unittest.main()
