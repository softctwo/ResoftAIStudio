"""报文签章与加密的可插拔接口，以及本机软件实现。作者：张彦龙。

密钥只经本机密钥库取用，本模块不保存、不记录密钥材料。
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Protocol

# SM2 曲线参数，来自公开的 GM/T 0003 曲线定义，仅用于本机软件实现。
_P = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFF
_A = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFC
_B = 0x28E9FA9E9D9F5E344D5A9E4BCF6509A7F39789F515AB8F92DDBCBD414D940E93
_N = 0xFFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFF7203DF6B21C6052B53BBF40939D54123
_GX = 0x32C4AE2C1F1981195F9904466A39C9948FE30BBFF2660BE1715A4589334C74C7
_GY = 0xBC3736A2F4F6779C59BDCEE36B692153D0A9877CC62A474002DF32E52139F0A0
_G = (_GX, _GY)

_SM4_SBOX = bytes(
    [
        0xD6, 0x90, 0xE9, 0xFE, 0xCC, 0xE1, 0x3D, 0xB7, 0x16, 0xB6, 0x14, 0xC2, 0x28, 0xFB, 0x2C, 0x05,
        0x2B, 0x67, 0x9A, 0x76, 0x2A, 0xBE, 0x04, 0xC3, 0xAA, 0x44, 0x13, 0x26, 0x49, 0x86, 0x06, 0x99,
        0x9C, 0x42, 0x50, 0xF4, 0x91, 0xEF, 0x98, 0x7A, 0x33, 0x54, 0x0B, 0x43, 0xED, 0xCF, 0xAC, 0x62,
        0xE4, 0xB3, 0x1C, 0xA9, 0xC9, 0x08, 0xE8, 0x95, 0x80, 0xDF, 0x94, 0xFA, 0x75, 0x8F, 0x3F, 0xA6,
        0x47, 0x07, 0xA7, 0xFC, 0xF3, 0x73, 0x17, 0xBA, 0x83, 0x59, 0x3C, 0x19, 0xE6, 0x85, 0x4F, 0xA8,
        0x68, 0x6B, 0x81, 0xB2, 0x71, 0x64, 0xDA, 0x8B, 0xF8, 0xEB, 0x0F, 0x4B, 0x70, 0x56, 0x9D, 0x35,
        0x1E, 0x24, 0x0E, 0x5E, 0x63, 0x58, 0xD1, 0xA2, 0x25, 0x22, 0x7C, 0x3B, 0x01, 0x21, 0x78, 0x87,
        0xD4, 0x00, 0x46, 0x57, 0x9F, 0xD3, 0x27, 0x52, 0x4C, 0x36, 0x02, 0xE7, 0xA0, 0xC4, 0xC8, 0x9E,
        0xEA, 0xBF, 0x8A, 0xD2, 0x40, 0xC7, 0x38, 0xB5, 0xA3, 0xF7, 0xF2, 0xCE, 0xF9, 0x61, 0x15, 0xA1,
        0xE0, 0xAE, 0x5D, 0xA4, 0x9B, 0x34, 0x1A, 0x55, 0xAD, 0x93, 0x32, 0x30, 0xF5, 0x8C, 0xB1, 0xE3,
        0x1D, 0xF6, 0xE2, 0x2E, 0x82, 0x66, 0xCA, 0x60, 0xC0, 0x29, 0x23, 0xAB, 0x0D, 0x53, 0x4E, 0x6F,
        0xD5, 0xDB, 0x37, 0x45, 0xDE, 0xFD, 0x8E, 0x2F, 0x03, 0xFF, 0x6A, 0x72, 0x6D, 0x6C, 0x5B, 0x51,
        0x8D, 0x1B, 0xAF, 0x92, 0xBB, 0xDD, 0xBC, 0x7F, 0x11, 0xD9, 0x5C, 0x41, 0x1F, 0x10, 0x5A, 0xD8,
        0x0A, 0xC1, 0x31, 0x88, 0xA5, 0xCD, 0x7B, 0xBD, 0x2D, 0x74, 0xD0, 0x12, 0xB8, 0xE5, 0xB4, 0xB0,
        0x89, 0x69, 0x97, 0x4A, 0x0C, 0x96, 0x77, 0x7E, 0x65, 0xB9, 0xF1, 0x09, 0xC5, 0x6E, 0xC6, 0x84,
        0x18, 0xF0, 0x7D, 0xEC, 0x3A, 0xDC, 0x4D, 0x20, 0x79, 0xEE, 0x5F, 0x3E, 0xD7, 0xCB, 0x39, 0x48,
    ]
)
_SM4_FK = (0xA3B1BAC6, 0x56AA3350, 0x677D9197, 0xB27022DC)
_SM4_CK = (
    0x00070E15, 0x1C232A31, 0x383F464D, 0x545B6269, 0x70777E85, 0x8C939AA1, 0xA8AFB6BD, 0xC4CBD2D9,
    0xE0E7EEF5, 0xFC030A11, 0x181F262D, 0x343B4249, 0x50575E65, 0x6C737A81, 0x888F969D, 0xA4ABB2B9,
    0xC0C7CED5, 0xDCE3EAF1, 0xF8FF060D, 0x141B2229, 0x30373E45, 0x4C535A61, 0x686F767D, 0x848B9299,
    0xA0A7AEB5, 0xBCC3CAD1, 0xD8DFE6ED, 0xF4FB0209, 0x10171E25, 0x2C333A41, 0x484F565D, 0x646B7279,
)


class Digest(Protocol):
    name: str

    def digest(self, data: bytes) -> bytes: ...


class Signer(Protocol):
    name: str

    def public_from_private(self, private: bytes) -> bytes: ...

    def sign(self, data: bytes, private: bytes, user_id: bytes = b"1234567812345678") -> bytes: ...

    def verify(self, data: bytes, signature: bytes, public: bytes, user_id: bytes = b"1234567812345678") -> bool: ...


class Cipher(Protocol):
    name: str

    def encrypt(self, data: bytes, key: bytes) -> bytes: ...

    def decrypt(self, data: bytes, key: bytes) -> bytes: ...


def _rotl(value, bits):
    return ((value << bits) | (value >> (32 - bits))) & 0xFFFFFFFF


def sm3_digest(data: bytes) -> bytes:
    """优先使用本机 SM3；缺少算法时退回软件实现。"""
    try:
        return hashlib.new("sm3", data).digest()
    except (ValueError, TypeError):
        return _sm3_soft(data)


def _sm3_soft(data: bytes) -> bytes:
    def ff(x, y, z, j):
        return (x ^ y ^ z) if j < 16 else ((x & y) | (x & z) | (y & z))

    def gg(x, y, z, j):
        return (x ^ y ^ z) if j < 16 else ((x & y) | ((~x) & z))

    def p0(x):
        return x ^ _rotl(x, 9) ^ _rotl(x, 17)

    def p1(x):
        return x ^ _rotl(x, 15) ^ _rotl(x, 23)

    length = len(data)
    data = data + b"\x80" + b"\x00" * ((55 - length) % 64) + (length * 8).to_bytes(8, "big")
    state = [
        0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
        0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E,
    ]
    for offset in range(0, len(data), 64):
        block = data[offset : offset + 64]
        w = [int.from_bytes(block[i : i + 4], "big") for i in range(0, 64, 4)]
        for j in range(16, 68):
            w.append(p1(w[j - 16] ^ w[j - 9] ^ _rotl(w[j - 3], 15)) ^ _rotl(w[j - 13], 7) ^ w[j - 6])
        w1 = [w[j] ^ w[j + 4] for j in range(64)]
        a, b, c, d, e, f, g, h = state
        for j in range(64):
            tj = 0x79CC4519 if j < 16 else 0x7A879D8A
            ss1 = _rotl((_rotl(a, 12) + e + _rotl(tj, j % 32)) & 0xFFFFFFFF, 7)
            ss2 = ss1 ^ _rotl(a, 12)
            tt1 = (ff(a, b, c, j) + d + ss2 + w1[j]) & 0xFFFFFFFF
            tt2 = (gg(e, f, g, j) + h + ss1 + w[j]) & 0xFFFFFFFF
            d, c, b, a = c, _rotl(b, 9), a, tt1
            h, g, f, e = g, _rotl(f, 19), e, p0(tt2)
        state = [x ^ y for x, y in zip(state, (a, b, c, d, e, f, g, h))]
    return b"".join(v.to_bytes(4, "big") for v in state)


def _sm4_tau(value):
    return (
        (_SM4_SBOX[(value >> 24) & 0xFF] << 24)
        | (_SM4_SBOX[(value >> 16) & 0xFF] << 16)
        | (_SM4_SBOX[(value >> 8) & 0xFF] << 8)
        | _SM4_SBOX[value & 0xFF]
    )


def _sm4_l(value):
    return value ^ _rotl(value, 2) ^ _rotl(value, 10) ^ _rotl(value, 18) ^ _rotl(value, 24)


def _sm4_lp(value):
    return value ^ _rotl(value, 13) ^ _rotl(value, 23)


def _sm4_keys(key: bytes):
    if len(key) != 16:
        raise ValueError("SM4 密钥须为 16 字节")
    k = [int.from_bytes(key[i : i + 4], "big") ^ _SM4_FK[i // 4] for i in range(0, 16, 4)]
    rounds = []
    for i in range(32):
        nxt = k[i] ^ _sm4_lp(_sm4_tau(k[i + 1] ^ k[i + 2] ^ k[i + 3] ^ _SM4_CK[i]))
        k.append(nxt)
        rounds.append(nxt)
    return rounds


def sm4_block(key: bytes, block: bytes, decrypt=False) -> bytes:
    if len(block) != 16:
        raise ValueError("SM4 分组须为 16 字节")
    rk = _sm4_keys(key)
    if decrypt:
        rk = list(reversed(rk))
    x = [int.from_bytes(block[i : i + 4], "big") for i in range(0, 16, 4)]
    for i in range(32):
        x.append(x[i] ^ _sm4_l(_sm4_tau(x[i + 1] ^ x[i + 2] ^ x[i + 3] ^ rk[i])))
    out = x[35].to_bytes(4, "big") + x[34].to_bytes(4, "big") + x[33].to_bytes(4, "big") + x[32].to_bytes(4, "big")
    return out


def _pkcs7_pad(data: bytes) -> bytes:
    pad = 16 - (len(data) % 16)
    return data + bytes([pad] * pad)


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data or len(data) % 16:
        raise ValueError("SM4 密文长度无效")
    pad = data[-1]
    if pad < 1 or pad > 16 or data[-pad:] != bytes([pad] * pad):
        raise ValueError("SM4 填充无效")
    return data[:-pad]


def sm4_cbc_encrypt(data: bytes, key: bytes, iv: bytes | None = None) -> bytes:
    iv = iv or os.urandom(16)
    if len(iv) != 16:
        raise ValueError("SM4 初始向量须为 16 字节")
    prev = iv
    out = bytearray(iv)
    padded = _pkcs7_pad(data)
    for i in range(0, len(padded), 16):
        block = bytes(a ^ b for a, b in zip(padded[i : i + 16], prev))
        prev = sm4_block(key, block)
        out.extend(prev)
    return bytes(out)


def sm4_cbc_decrypt(data: bytes, key: bytes) -> bytes:
    if len(data) < 32 or len(data) % 16:
        raise ValueError("SM4 密文长度无效")
    prev, body = data[:16], data[16:]
    plain = bytearray()
    for i in range(0, len(body), 16):
        block = body[i : i + 16]
        plain.extend(a ^ b for a, b in zip(sm4_block(key, block, decrypt=True), prev))
        prev = block
    return _pkcs7_unpad(bytes(plain))


def _inv(value, modulus):
    return pow(value, -1, modulus)


def _on_curve(point):
    if point is None:
        return True
    x, y = point
    return (y * y - (x * x * x + _A * x + _B)) % _P == 0


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    x1, y1 = p
    x2, y2 = q
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if p == q:
        lam = ((3 * x1 * x1 + _A) * _inv(2 * y1, _P)) % _P
    else:
        lam = ((y2 - y1) * _inv((x2 - x1) % _P, _P)) % _P
    x3 = (lam * lam - x1 - x2) % _P
    y3 = (lam * (x1 - x3) - y1) % _P
    return (x3, y3)


def _mul(k, point=_G):
    result = None
    addend = point
    while k:
        if k & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        k >>= 1
    return result


def _int_bytes(value, size=32):
    return value.to_bytes(size, "big")


def sm2_public(private: bytes) -> bytes:
    d = int.from_bytes(private, "big")
    if not 1 <= d < _N:
        raise ValueError("SM2 私钥无效")
    point = _mul(d)
    if point is None or not _on_curve(point):
        raise ValueError("SM2 公钥无效")
    return b"\x04" + _int_bytes(point[0]) + _int_bytes(point[1])


def _parse_public(public: bytes):
    if len(public) != 65 or public[0] != 4:
        raise ValueError("SM2 公钥须为未压缩 65 字节")
    point = (int.from_bytes(public[1:33], "big"), int.from_bytes(public[33:], "big"))
    if not _on_curve(point):
        raise ValueError("SM2 公钥不在曲线上")
    return point


def sm2_za(public: bytes, user_id: bytes = b"1234567812345678") -> bytes:
    if not user_id or len(user_id) > 8191:
        raise ValueError("SM2 用户标识无效")
    point = _parse_public(public)
    entl = (len(user_id) * 8).to_bytes(2, "big")
    body = (
        entl
        + user_id
        + _int_bytes(_A)
        + _int_bytes(_B)
        + _int_bytes(_GX)
        + _int_bytes(_GY)
        + _int_bytes(point[0])
        + _int_bytes(point[1])
    )
    return sm3_digest(body)


def sm2_sign(data: bytes, private: bytes, user_id: bytes = b"1234567812345678") -> bytes:
    d = int.from_bytes(private, "big")
    public = sm2_public(private)
    e = int.from_bytes(sm3_digest(sm2_za(public, user_id) + data), "big")
    while True:
        k = int.from_bytes(os.urandom(32), "big") % _N
        if k == 0:
            continue
        point = _mul(k)
        if point is None:
            continue
        r = (e + point[0]) % _N
        if r == 0 or r + k == _N:
            continue
        s = (_inv(1 + d, _N) * (k - r * d)) % _N
        if s == 0:
            continue
        return _int_bytes(r) + _int_bytes(s)


def sm2_verify(data: bytes, signature: bytes, public: bytes, user_id: bytes = b"1234567812345678") -> bool:
    if len(signature) != 64:
        return False
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    try:
        point = _parse_public(public)
    except ValueError:
        return False
    e = int.from_bytes(sm3_digest(sm2_za(public, user_id) + data), "big")
    t = (r + s) % _N
    if t == 0:
        return False
    mixed = _add(_mul(s), _mul(t, point))
    if mixed is None:
        return False
    return (e + mixed[0]) % _N == r


def generate_sm2_private() -> bytes:
    while True:
        private = os.urandom(32)
        d = int.from_bytes(private, "big")
        if 1 <= d < _N:
            return private


class Sm3Digest:
    name = "SM3"

    def digest(self, data: bytes) -> bytes:
        return sm3_digest(data)


class Sm2Signer:
    name = "SM2"

    def public_from_private(self, private: bytes) -> bytes:
        return sm2_public(private)

    def sign(self, data: bytes, private: bytes, user_id: bytes = b"1234567812345678") -> bytes:
        return sm2_sign(data, private, user_id)

    def verify(self, data: bytes, signature: bytes, public: bytes, user_id: bytes = b"1234567812345678") -> bool:
        return sm2_verify(data, signature, public, user_id)


class Sm4Cipher:
    name = "SM4"

    def encrypt(self, data: bytes, key: bytes) -> bytes:
        return sm4_cbc_encrypt(data, key)

    def decrypt(self, data: bytes, key: bytes) -> bytes:
        return sm4_cbc_decrypt(data, key)


DIGESTS = {"SM3": Sm3Digest()}
SIGNERS = {"SM2": Sm2Signer()}
CIPHERS = {"SM4": Sm4Cipher()}


def digest_for(name):
    key = (name or "").upper()
    if key not in DIGESTS:
        raise ValueError("未登记的摘要算法：" + (name or ""))
    return DIGESTS[key]


def signer_for(name):
    key = (name or "").upper()
    if key not in SIGNERS:
        raise ValueError("未登记的签章算法：" + (name or ""))
    return SIGNERS[key]


def cipher_for(name):
    key = (name or "").upper()
    if key not in CIPHERS:
        raise ValueError("未登记的加密算法：" + (name or ""))
    return CIPHERS[key]


def same_digest(left: bytes, right: bytes) -> bool:
    return hmac.compare_digest(left, right)
