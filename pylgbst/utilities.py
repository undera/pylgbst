import binascii
import logging
from struct import unpack

log = logging.getLogger(__name__)

def check_unpack(seq, index, pattern, size):
    """Check that we got size bytes, if so, unpack using pattern"""
    data = seq[index: index + size]
    assert len(data) == size, "Unexpected data len %d, expected %d" % (len(data), size)
    return unpack(pattern, data)[0]


def usbyte(seq, index):
    return check_unpack(seq, index, "<B", 1)


def ushort(seq, index):
    return check_unpack(seq, index, "<H", 2)


def usint(seq, index):
    return check_unpack(seq, index, "<I", 4)


def str2hex(data):
    if not isinstance(data, (bytes, bytearray)):
        data = bytes(data, "ascii")
    hexed = binascii.hexlify(data)
    return hexed


def abs_scaled_100(relative):
    if relative < -1.0:
        log.warning("Speed cannot be less than -1")
        relative = -1.0

    if relative > 1.0:
        log.warning("Speed cannot be more than 1")
        relative = 1.0

    # scale of 100 is proven by experiments; 0.07 * 100 is 7.000000000000001
    return int(round(relative * 100))
