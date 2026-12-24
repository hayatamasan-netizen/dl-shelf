"""Vulkan が使えるかの確認（Proton は Windows の描画を Vulkan に変えて動かす）。画面を持たない部分。
ローダ（libvulkan.so.1）を開き、インスタンスを作って、描画に使える装置（GPU）を数える。"""
from __future__ import annotations

import ctypes


def check() -> tuple[str, str]:
    """("ok"|"no-loader"|"no-device"|"error", 説明)。何も描かないので、軽い。"""
    try:
        vk = ctypes.CDLL("libvulkan.so.1")
    except OSError:
        return "no-loader", "Vulkan のライブラリ（libvulkan.so.1）が見つかりません"

    class AppInfo(ctypes.Structure):
        _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("pApplicationName", ctypes.c_char_p),
                    ("applicationVersion", ctypes.c_uint32), ("pEngineName", ctypes.c_char_p),
                    ("engineVersion", ctypes.c_uint32), ("apiVersion", ctypes.c_uint32)]

    class InstInfo(ctypes.Structure):
        _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                    ("pApplicationInfo", ctypes.POINTER(AppInfo)), ("enabledLayerCount", ctypes.c_uint32),
                    ("ppEnabledLayerNames", ctypes.c_void_p), ("enabledExtensionCount", ctypes.c_uint32),
                    ("ppEnabledExtensionNames", ctypes.c_void_p)]

    try:
        app = AppInfo(0, None, b"dl-shelf-check", 1, b"none", 1, (1 << 22) | (0 << 12))  # 1.0
        app.sType = 0  # VK_STRUCTURE_TYPE_APPLICATION_INFO
        info = InstInfo(1, None, 0, ctypes.pointer(app), 0, None, 0, None)  # 1 = INSTANCE_CREATE_INFO
        inst = ctypes.c_void_p()
        vk.vkCreateInstance.argtypes = [ctypes.POINTER(InstInfo), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        vk.vkCreateInstance.restype = ctypes.c_int
        r = vk.vkCreateInstance(ctypes.byref(info), None, ctypes.byref(inst))
        if r != 0:
            return ("no-device" if r == -9 else "error"), f"Vulkan を初期化できません（コード {r}。ドライバが入っていない可能性があります）"  # -9 = INCOMPATIBLE_DRIVER
        n = ctypes.c_uint32(0)
        vk.vkEnumeratePhysicalDevices.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        vk.vkEnumeratePhysicalDevices.restype = ctypes.c_int
        r = vk.vkEnumeratePhysicalDevices(inst, ctypes.byref(n), None)
        vk.vkDestroyInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        vk.vkDestroyInstance(inst, None)
        if r != 0 or n.value == 0:
            return "no-device", "Vulkan が使える GPU が見つかりません（ドライバが入っていないか、古い GPU です）"
        return "ok", f"Vulkan 対応の装置 {n.value} 台"
    except Exception as e:  # noqa: BLE001  確認そのものの失敗では、起動を止めない
        return "error", f"Vulkan の確認に失敗しました: {e}"
