import importlib.util
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class BootFdtTests(unittest.TestCase):
    """The firmware FDT builder reads the tree, so its parser must not be lenient."""

    def setUp(self):
        self.build = load("build-boot-fdt")

    def test_memory_ranges_reads_the_live_tree_shape(self):
        dts = (
            "/dts-v1/;\n\n/ {\n"
            "\tmemory {\n\t\tdevice_type = \"memory\";\n"
            "\t\treg = <0x00 0x81300000 0x00 0x100000 0x08 0x80000000 0x01 0x80000000>;\n"
            "\t};\n"
            "\treserved-memory {\n\t\t#address-cells = <0x02>;\n\t\treg = <0x00 0x00 0x00 0x00>;\n\t};\n"
            "};\n"
        )
        self.assertEqual(self.build.memory_ranges(dts),
                         [(0x81300000, 0x100000), (0x8_80000000, 0x1_80000000)])

    def test_a_memory_node_without_reg_is_refused(self):
        with self.assertRaises(SystemExit):
            self.build.memory_ranges("/dts-v1/;\n\n/ {\n\tmemory {\n\t\tdevice_type = \"memory\";\n\t};\n};\n")

    def test_cpu_count_counts_device_type_not_labels(self):
        dts = "\t\tCPU0: cpu@0 {\n\t\t\tdevice_type = \"cpu\";\n\t\t};\n\t\tcpu@100 {\n\t\t\tdevice_type = \"cpu\";\n\t\t};\n"
        self.assertEqual(self.build.cpu_count(dts), 2)


class BootImageCheckTests(unittest.TestCase):
    """The offline reader rejects the failures that cost a cable to find."""

    def setUp(self):
        self.check = load("check-boot-images")

    def image(self, kernel, ramdisk=b""):
        page = 4096
        head = bytearray(page)
        head[0:8] = b"ANDROID!"
        struct.pack_into("<IIII", head, 8, len(kernel), len(ramdisk), 0, 1584)
        struct.pack_into("<I", head, 40, 4)
        body = kernel + bytes(-len(kernel) % page) + ramdisk + bytes(-len(ramdisk) % page)
        return bytes(head) + body

    def firmware(self, load=0xA7100000, size=0x300000, shim=256):
        blob = bytearray(shim + size)
        struct.pack_into("<QQ", blob, 8, load, shim + size)
        blob[56:60] = b"ARM\x64"
        blob[shim + 0x10:shim + 0x20] = b"ONYX_FV_00000000"  # the FV name, non-zero as built
        blob[shim + 0x28:shim + 0x2C] = b"_FVH"
        struct.pack_into("<Q", blob, shim + 0x20, size)
        return bytes(blob)

    def test_a_good_section_passes_and_reports_the_volume_digest(self):
        kernel = self.firmware()
        parsed = self.check.check_header(self.image(kernel))
        self.assertEqual(parsed["header_version"], 4)
        report = self.check.check_kernel(kernel, 0xA7100000, 0x300000)
        self.assertEqual(report["shim"], 256)
        self.assertEqual(report["firmware_bytes"], 0x300000)
        self.assertEqual(report["appended"], b"")

    def test_wrong_load_address_is_refused(self):
        with self.assertRaises(SystemExit):
            self.check.check_kernel(self.firmware(load=0x80000000), 0xA7100000, 0x300000)

    def test_volume_without_fv_header_is_refused(self):
        kernel = bytearray(self.firmware())
        kernel[256 + 0x28:256 + 0x2C] = b"junk"
        with self.assertRaises(SystemExit):
            self.check.check_kernel(bytes(kernel), 0xA7100000, 0x300000)

    def test_a_tree_shorter_than_its_header_is_refused(self):
        with self.assertRaises(SystemExit):
            self.check.check_dtb(b"\xd0\x0d\xfe\xed" + struct.pack(">I", 4096) + bytes(64))


if __name__ == "__main__":
    unittest.main()
