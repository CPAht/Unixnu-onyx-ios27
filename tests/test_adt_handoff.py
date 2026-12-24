"""Offline tests for the host-side ADT build. No phone, no firmware tree, no boot.

The checker's job is to catch the ways the payload hand-off silently goes wrong, so most of
these tests mutate board.toml and assert the checker refuses the result. The ADT itself is
generated with a constant seed and is never a boot artifact.
"""
import importlib.util
import shutil
import tomllib
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('adt_handoff', ROOT / 'scripts/adt_handoff.py')
ADT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ADT)

HAVE_DTC = shutil.which('dtc') is not None
HAVE_UPSTREAM = (ROOT / '..' / 'UniXNU' / 'scripts' / 'unixnu' / 'devicetree.py').is_file()


@unittest.skipUnless(HAVE_DTC and HAVE_UPSTREAM, 'needs dtc and the UniXNU checkout')
class AdtHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def board_with(self, **changes):
        """A copy of board.toml with adt__<key> or payload__<key> overridden."""
        board = tomllib.loads((ROOT / 'board.toml').read_text(encoding='utf-8'))
        for key, value in changes.items():
            section, _, name = key.rpartition('__')
            target = {'adt': board['payload']['adt'], 'payload': board['payload']}[section or 'payload']
            target[name] = value
        path = self.dir / 'board.toml'
        path.write_text(self._emit(board), encoding='utf-8')
        return path

    @staticmethod
    def _emit(board):
        lines = ['schema_version = 2', '[board]', f'example = {str(board["board"]["example"]).lower()}']
        lines += ['[package]', f'unixnu = "{board["package"]["unixnu"]}"', '[package.defconfig]']
        lines += [f'"{name}" = "{config}"' for name, config in board['package']['defconfig'].items()]
        lines.append('[payload]')
        lines.append(f'dram_size = "{board["payload"]["dram_size"]}"')
        lines.append('[payload.adt]')
        for key, value in board['payload']['adt'].items():
            lines.append(f'{key} = "{value}"')
        return '\n'.join(lines) + '\n'

    def test_the_real_board_produces_an_adt_the_loader_can_read(self):
        report = ADT.build(unique_chip_id='0x11', out=None)
        self.assertGreater(report['bytes'], 1024)
        self.assertEqual(report['dram_base'], '0xA00000000')
        self.assertEqual(report['dram_size'], '0x200000000')
        self.assertEqual(report['darwinboot_memory_size'], '0x100000000')
        self.assertEqual(int(report['chip_id'], 16), 0x8015)
        self.assertEqual(report['unique_chip_id'], 'withheld',
                         'the seed must never be written into a report')

    def test_decimal_chip_id_spelling_is_refused(self):
        path = self.board_with(adt__chip_id='32789')
        with self.assertRaises(SystemExit) as caught:
            ADT.build(unique_chip_id='0x11', out=None, board_path=path)
        self.assertIn('0x32789', str(caught.exception))

    def test_dram_size_must_equal_the_dts_window(self):
        path = self.board_with(payload__dram_size='0x100000000')
        with self.assertRaises(SystemExit) as caught:
            ADT.build(unique_chip_id='0x11', out=None, board_path=path)
        self.assertIn('dram_size differs', str(caught.exception))

    def test_darwinboot_window_cannot_exceed_the_adt_dram(self):
        path = self.board_with(adt__owned_memory_size='0x400000000')
        with self.assertRaises(SystemExit) as caught:
            ADT.build(unique_chip_id='0x11', out=None, board_path=path)
        self.assertIn('exceeds the ADT DRAM', str(caught.exception))

    def test_an_out_path_gets_the_blob_and_a_sidecar_without_the_seed(self):
        target = self.dir / 'kernel.macho.adt'
        ADT.build(unique_chip_id='0x1122334455667788', out=target)
        self.assertTrue(target.is_file())
        sidecar = target.with_suffix('.adt.json').read_text(encoding='utf-8')
        self.assertNotIn('1122334455667788', sidecar)
        self.assertIn('unique_chip_id_sha256', sidecar)


@unittest.skipUnless(HAVE_DTC and HAVE_UPSTREAM, 'needs dtc and the UniXNU checkout')
class DtsWindowTests(unittest.TestCase):
    def test_the_board_tree_declares_exactly_one_window(self):
        base, size = ADT.dts_window(ROOT / 'dts' / 'onyx-bringup.dts')
        self.assertEqual((base, size), (0xA00000000, 0x200000000))
        self.assertEqual(base % (1 << 30), 0, 'the chosen window is GiB aligned')
        self.assertEqual(size % 0x200000, 0, 'the ADT requires 2 MiB steps')

    def test_two_windows_are_refused_before_any_blob_is_built(self):
        text = (ROOT / 'dts' / 'onyx-bringup.dts').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as temp:
            dts = Path(temp) / 'two.dts'
            dts.write_text(text.replace('reg = <0xA 0x0 0x2 0x0>;',
                                        'reg = <0xA 0x0 0x2 0x0>, <0x0 0xE3720000 0x0 0x17CE0000>;'),
                           encoding='utf-8')
            with self.assertRaises(SystemExit) as caught:
                ADT.dts_window(dts)
        self.assertIn('the ADT takes one', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
