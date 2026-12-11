import importlib.util
from pathlib import Path
import struct
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('image', ROOT / 'tools/yk_l1_image.py')
image = importlib.util.module_from_spec(spec)
spec.loader.exec_module(image)


class ImageTests(unittest.TestCase):
    def make_image(self):
        data = bytearray(600000)
        kernel_end = 300000
        struct.pack_into('>7I', data, 0, 0x27051956, 0, 0, len(data) - 64,
                         0x80000000, 0x80000000, 0)
        data[28:32] = bytes([5, 5, 2, 3])
        data[36:41] = b'YK-L1'
        struct.pack_into('>I', data, 60, kernel_end)
        data[kernel_end:kernel_end + 4] = b'hsqs'
        struct.pack_into('<H', data, kernel_end + 28, 4)
        struct.pack_into('<Q', data, kernel_end + 40, len(data) - kernel_end)
        return self.crc(data)

    def crc(self, data):
        struct.pack_into('>I', data, 24, zlib.crc32(data[64:]))
        struct.pack_into('>I', data, 4, 0)
        struct.pack_into('>I', data, 4, zlib.crc32(data[:64]))
        return data

    def test_accept_and_mark_unverified(self):
        result = image.inspect_image(self.make_image())
        self.assertEqual(result['product'], 'YK-L1')
        self.assertFalse(result['hardware_tested'])
        self.assertFalse(result['openwrt_sysupgrade_compatible'])

    def test_reject_corruption(self):
        for offset in (4, 10000):
            data = self.make_image()
            data[offset] ^= 1
            with self.assertRaises(ValueError):
                image.inspect_image(data)

    def test_reject_wrong_product(self):
        data = self.make_image()
        data[40] = ord('C')
        with self.assertRaises(ValueError):
            image.inspect_image(self.crc(data))

    def test_reject_bad_rootfs(self):
        data = self.make_image()
        struct.pack_into('<Q', data, 300040, len(data))
        with self.assertRaises(ValueError):
            image.inspect_image(self.crc(data))

    def test_reject_bad_boundary(self):
        data = self.make_image()
        struct.pack_into('>I', data, 60, 301000)
        with self.assertRaises(ValueError):
            image.inspect_image(self.crc(data))

    def test_reject_oversized(self):
        with self.assertRaises(ValueError):
            image.inspect_image(b'\0' * (image.MAX_SIZE + 1))


if __name__ == '__main__':
    unittest.main()
