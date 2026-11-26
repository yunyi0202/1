# -*- coding: utf-8 -*-
"""不装任何第三方包的 Windows 离线语音（SAPI）最小实现。

pyttsx3 / comtypes 在这台机器上装不了（pip 被拦），但系统自带的
SAPI.SpVoice 是 COM 组件，用 ctypes 直接调就能朗读——纯离线、零依赖。

这里只实现真正需要的三件事：GetIDsOfNames、Invoke(Speak)、Release。
"""

import ctypes
from ctypes import (POINTER, Structure, byref, c_long, c_ubyte, c_uint,
                    c_ulong, c_ushort, c_void_p, c_wchar_p)

CLSCTX_INPROC_SERVER = 1
DISPATCH_METHOD = 1
LOCALE_USER_DEFAULT = 0x400
DISP_E_MEMBERNOTFOUND = -2147352573


class GUID(Structure):
    _fields_ = [("Data1", c_ulong),
                ("Data2", c_ushort),
                ("Data3", c_ushort),
                ("Data4", c_ubyte * 8)]


class VARIANT(Structure):
    _fields_ = [("vt", c_ushort),
                ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                ("bstrVal", c_void_p)]


class DISPPARAMS(Structure):
    _fields_ = [("rgvarg", POINTER(VARIANT)),
                ("rgdispidNamedArgs", c_void_p),
                ("cArgs", c_uint),
                ("cNamedArgs", c_uint)]


VT_BSTR = 8

ole32 = ctypes.oledll.ole32
# 用 WinDLL 单独加载 oleaut32：oledll 会把每个函数的 restype 强制成 HRESULT，
# SysAllocString 返回的 64 位指针会被截成 32 位，传给 COM 就是野指针
# （表现为 access violation 或被当成 HRESULT 溢出）。
oleaut32 = ctypes.WinDLL("oleaut32")
oleaut32.SysAllocString.restype = c_void_p
oleaut32.SysAllocString.argtypes = [c_wchar_p]
oleaut32.SysFreeString.restype = None
oleaut32.SysFreeString.argtypes = [c_void_p]

_initialized = False


def _co_init():
    global _initialized
    if not _initialized:
        ctypes.oledll.ole32.CoInitialize(None)
        _initialized = True


class Voice:
    """一个 SAPI 语音对象。keep 引用到对象释放为止。"""

    def __init__(self, rate=0, volume=100):
        _co_init()
        clsid = GUID()
        ole32.CLSIDFromProgID(c_wchar_p("SAPI.SpVoice"), byref(clsid))
        iid = GUID(0x00020400, 0x0000, 0x0000,
                   (c_ubyte * 8)(0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46))
        self.ptr = c_void_p()
        ole32.CoCreateInstance(byref(clsid), None, CLSCTX_INPROC_SERVER,
                               byref(iid), byref(self.ptr))
        if not self.ptr:
            raise RuntimeError("无法创建 SAPI.SpVoice")
        vtbl = ctypes.cast(self.ptr, POINTER(POINTER(c_void_p))).contents
        self._release = ctypes.WINFUNCTYPE(c_ulong, c_void_p)(vtbl[2])
        self._get_ids = ctypes.WINFUNCTYPE(
            c_long, c_void_p, POINTER(GUID), POINTER(c_wchar_p),
            c_uint, c_ulong, POINTER(c_long))(vtbl[5])
        self._invoke = ctypes.WINFUNCTYPE(
            c_long, c_void_p, c_long, POINTER(GUID), c_ulong, c_ushort,
            POINTER(DISPPARAMS), POINTER(VARIANT),
            c_void_p, c_void_p)(vtbl[6])
        self._null_iid = GUID(0, 0, 0, (c_ubyte * 8)())
        self.set_rate(rate)
        self.set_volume(volume)

    # ---------------------------------------------------------- 属性
    def _dispid(self, name):
        ids = (c_long * 1)()
        names = (c_wchar_p * 1)(name)
        hr = self._get_ids(self.ptr, byref(self._null_iid), names, 1,
                           LOCALE_USER_DEFAULT, ids)
        if hr != 0:
            raise RuntimeError(f"找不到属性 {name}: {hr}")
        return ids[0]

    def _put_int(self, name, value):
        dispid = self._dispid(name)
        arg = VARIANT(vt=3, r1=0, r2=0, r3=0, bstrVal=None)   # VT_I4
        ctypes.cast(byref(arg), POINTER(c_long))[1] = int(value)
        params = DISPPARAMS(ctypes.cast(byref(arg), POINTER(VARIANT)), None, 1, 0)
        self._invoke(self.ptr, dispid, byref(self._null_iid), LOCALE_USER_DEFAULT,
                     4, byref(params), None, None, None)       # DISPATCH_PROPERTYPUT

    def set_rate(self, rate):
        """语速 -10..10"""
        try:
            self._put_int("Rate", max(-10, min(10, int(rate))))
        except Exception:
            pass

    def set_volume(self, volume):
        try:
            self._put_int("Volume", max(0, min(100, int(volume))))
        except Exception:
            pass

    # ---------------------------------------------------------- 朗读
    def speak(self, text, wait=True):
        dispid = self._dispid("Speak")
        bstr = oleaut32.SysAllocString(c_wchar_p(text))
        arg = VARIANT(vt=VT_BSTR, r1=0, r2=0, r3=0, bstrVal=bstr)
        params = DISPPARAMS(ctypes.cast(byref(arg), POINTER(VARIANT)), None, 1, 0)
        flags = 0 if wait else 1          # 1 = SVSFlagsAsync
        hr = self._invoke(self.ptr, dispid, byref(self._null_iid),
                          LOCALE_USER_DEFAULT, DISPATCH_METHOD, byref(params),
                          None, None, None)
        if not wait:
            oleaut32.SysFreeString(bstr)
        if hr != 0:
            raise RuntimeError(f"Speak 失败: {hr}")

    def stop(self):
        try:
            dispid = self._dispid("Pause")
            params = DISPPARAMS(None, None, 0, 0)
            self._invoke(self.ptr, dispid, byref(self._null_iid),
                         LOCALE_USER_DEFAULT, DISPATCH_METHOD, byref(params),
                         None, None, None)
        except Exception:
            pass

    def close(self):
        try:
            self._release(self.ptr)
        except Exception:
            pass
        self.ptr = c_void_p()


if __name__ == "__main__":
    import sys
    text = sys.argv[1] if len(sys.argv) > 1 else "测试一下语音，能听见吗？"
    v = Voice(rate=0, volume=100)
    v.speak(text, wait=True)
    v.close()
    print("spoken:", text)
