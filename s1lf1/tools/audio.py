"""Native Windows Core Audio (WASAPI) master volume and mute control.

Uses ``comtypes`` to talk directly to ``IMMDeviceEnumerator`` -> ``IMMDevice`` ->
``IAudioEndpointVolume`` on the current default render endpoint (``eRender``),
avoiding PowerShell subprocesses, runtime C# compilation, and simulated key
events.  Every write operation reads back the actual endpoint state to verify
the change.
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, c_float, c_int, c_uint, c_void_p

import comtypes
from comtypes import CLSCTX_ALL, COMMETHOD, GUID, IUnknown

# Windows Core Audio CLSIDs & IIDs
CLSID_MMDeviceEnumerator = GUID('{BCDE0395-E52F-467C-8E3D-C4579291692E}')
IID_IMMDeviceEnumerator = GUID('{A95664D2-9614-4F35-A746-DE8DB63617E6}')
IID_IMMDevice = GUID('{D666063F-1587-4E43-81F1-B948E807363F}')
IID_IAudioEndpointVolume = GUID('{5CDF2C82-841E-4546-9722-0CF74078229A}')
IID_IPropertyStore = GUID('{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}')

# EDataFlow / ERole / STGM constants
_E_RENDER = 0
_E_CONSOLE = 0
_E_MULTIMEDIA = 1
_STGM_READ = 0x00000000

# PKEY_Device_FriendlyName: {a45c254e-df1c-4efd-8020-67d146a850e0}, pid 14
_PKEY_DEVICE_FRIENDLY_NAME_FMTID = GUID('{A45C254E-DF1C-4EFD-8020-67D146A850E0}')
_PKEY_DEVICE_FRIENDLY_NAME_PID = 14


class AudioControlError(RuntimeError):
    """Raised when Windows Core Audio cannot be queried or updated."""


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [
        ('fmtid', GUID),
        ('pid', c_uint),
    ]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ('vt', ctypes.c_ushort),
        ('wReserved1', ctypes.c_ushort),
        ('wReserved2', ctypes.c_ushort),
        ('wReserved3', ctypes.c_ushort),
        ('pwszVal', ctypes.c_wchar_p),
        ('pad', ctypes.c_void_p),
    ]


class IPropertyStore(IUnknown):
    _iid_ = IID_IPropertyStore
    _methods_ = [
        COMMETHOD([], ctypes.HRESULT, 'GetCount', (['out'], POINTER(c_uint), 'cProps')),
        COMMETHOD([], ctypes.HRESULT, 'GetAt', (['in'], c_uint, 'iProp'), (['out'], POINTER(_PROPERTYKEY), 'pkey')),
        COMMETHOD([], ctypes.HRESULT, 'GetValue', (['in'], POINTER(_PROPERTYKEY), 'key'), (['out'], POINTER(_PROPVARIANT), 'pv')),
    ]


class IAudioEndpointVolume(IUnknown):
    _iid_ = IID_IAudioEndpointVolume
    _methods_ = [
        COMMETHOD([], ctypes.HRESULT, 'RegisterControlChangeNotify', (['in'], c_void_p, 'pNotify')),
        COMMETHOD([], ctypes.HRESULT, 'UnregisterControlChangeNotify', (['in'], c_void_p, 'pNotify')),
        COMMETHOD([], ctypes.HRESULT, 'GetChannelCount', (['out'], POINTER(c_uint), 'pnChannelCount')),
        COMMETHOD([], ctypes.HRESULT, 'SetMasterVolumeLevel', (['in'], c_float, 'fLevelDB'), (['in'], POINTER(GUID), 'pguidEventContext')),
        COMMETHOD([], ctypes.HRESULT, 'SetMasterVolumeLevelScalar', (['in'], c_float, 'fLevel'), (['in'], POINTER(GUID), 'pguidEventContext')),
        COMMETHOD([], ctypes.HRESULT, 'GetMasterVolumeLevel', (['out'], POINTER(c_float), 'pfLevelDB')),
        COMMETHOD([], ctypes.HRESULT, 'GetMasterVolumeLevelScalar', (['out'], POINTER(c_float), 'pfLevel')),
        COMMETHOD([], ctypes.HRESULT, 'SetChannelVolumeLevel', (['in'], c_uint, 'nChannel'), (['in'], c_float, 'fLevelDB'), (['in'], POINTER(GUID), 'pguidEventContext')),
        COMMETHOD([], ctypes.HRESULT, 'SetChannelVolumeLevelScalar', (['in'], c_uint, 'nChannel'), (['in'], c_float, 'fLevel'), (['in'], POINTER(GUID), 'pguidEventContext')),
        COMMETHOD([], ctypes.HRESULT, 'GetChannelVolumeLevel', (['in'], c_uint, 'nChannel'), (['out'], POINTER(c_float), 'pfLevelDB')),
        COMMETHOD([], ctypes.HRESULT, 'GetChannelVolumeLevelScalar', (['in'], c_uint, 'nChannel'), (['out'], POINTER(c_float), 'pfLevel')),
        COMMETHOD([], ctypes.HRESULT, 'SetMute', (['in'], c_int, 'bMute'), (['in'], POINTER(GUID), 'pguidEventContext')),
        COMMETHOD([], ctypes.HRESULT, 'GetMute', (['out'], POINTER(c_int), 'pbMute')),
    ]


class IMMDevice(IUnknown):
    _iid_ = IID_IMMDevice
    _methods_ = [
        COMMETHOD(
            [],
            ctypes.HRESULT,
            'Activate',
            (['in'], POINTER(GUID), 'iid'),
            (['in'], c_uint, 'dwClsCtx'),
            (['in'], c_void_p, 'pActivationParams'),
            (['out'], POINTER(POINTER(IUnknown)), 'ppInterface'),
        ),
        COMMETHOD([], ctypes.HRESULT, 'OpenPropertyStore', (['in'], c_uint, 'stgmAccess'), (['out'], POINTER(POINTER(IPropertyStore)), 'ppProperties')),
        COMMETHOD([], ctypes.HRESULT, 'GetId', (['out'], POINTER(ctypes.c_wchar_p), 'ppstrId')),
        COMMETHOD([], ctypes.HRESULT, 'GetState', (['out'], POINTER(c_uint), 'pdwState')),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = IID_IMMDeviceEnumerator
    _methods_ = [
        COMMETHOD([], ctypes.HRESULT, 'EnumAudioEndpoints', (['in'], c_uint, 'dataFlow'), (['in'], c_uint, 'dwStateMask'), (['out'], POINTER(c_void_p), 'ppDevices')),
        COMMETHOD([], ctypes.HRESULT, 'GetDefaultAudioEndpoint', (['in'], c_uint, 'dataFlow'), (['in'], c_uint, 'role'), (['out'], POINTER(POINTER(IMMDevice)), 'ppEndpoint')),
    ]


def _get_device_friendly_name(device: IMMDevice) -> str:
    """Best-effort lookup of the Windows playback endpoint's friendly name."""
    try:
        store = device.OpenPropertyStore(_STGM_READ)
        key = _PROPERTYKEY(_PKEY_DEVICE_FRIENDLY_NAME_FMTID, _PKEY_DEVICE_FRIENDLY_NAME_PID)
        pv = store.GetValue(ctypes.byref(key))
        if pv.vt == 31 and pv.pwszVal:  # VT_LPWSTR
            return str(pv.pwszVal)
    except Exception:
        pass
    return 'Default Playback Device'


def _open_default_endpoint():
    """Return ``(endpoint_volume, device_name)`` for the current default render device."""
    enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, interface=IMMDeviceEnumerator)
    device = None
    last_exc = None
    for role in (_E_CONSOLE, _E_MULTIMEDIA):
        try:
            device = enumerator.GetDefaultAudioEndpoint(_E_RENDER, role)
            if device:
                break
        except Exception as exc:
            last_exc = exc
    if not device:
        raise AudioControlError(f'No active Windows playback device found ({last_exc}).')

    device_name = _get_device_friendly_name(device)
    epv_unk = device.Activate(ctypes.byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None)
    epv = epv_unk.QueryInterface(IAudioEndpointVolume)
    return epv, device_name


def _with_com(fn):
    """Run ``fn()`` with COM initialized on the current thread."""
    comtypes.CoInitialize()
    try:
        return fn()
    except AudioControlError:
        raise
    except Exception as exc:
        raise AudioControlError(str(exc)) from exc
    finally:
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def get_master_volume() -> dict:
    """Read the current Windows default playback endpoint volume, mute state, and name."""
    def _read():
        epv, device_name = _open_default_endpoint()
        scalar = float(epv.GetMasterVolumeLevelScalar())
        muted = bool(epv.GetMute())
        return {
            'level': int(round(max(0.0, min(1.0, scalar)) * 100)),
            'scalar': scalar,
            'muted': muted,
            'device_name': device_name,
        }
    return _with_com(_read)


def set_master_volume(level: int) -> dict:
    """Set the Windows default playback endpoint volume (0-100) and read back to verify."""
    target = max(0, min(100, int(level)))
    scalar_target = target / 100.0

    def _write():
        epv, device_name = _open_default_endpoint()
        epv.SetMasterVolumeLevelScalar(c_float(scalar_target), None)
        actual_scalar = float(epv.GetMasterVolumeLevelScalar())
        actual_level = int(round(max(0.0, min(1.0, actual_scalar)) * 100))
        muted = bool(epv.GetMute())
        return {
            'requested': target,
            'level': actual_level,
            'scalar': actual_scalar,
            'muted': muted,
            'device_name': device_name,
        }
    return _with_com(_write)


def set_master_mute(muted: bool) -> dict:
    """Mute or unmute the Windows default playback endpoint and read back to verify."""
    want_mute = bool(muted)

    def _write():
        epv, device_name = _open_default_endpoint()
        epv.SetMute(1 if want_mute else 0, None)
        actual_muted = bool(epv.GetMute())
        actual_scalar = float(epv.GetMasterVolumeLevelScalar())
        actual_level = int(round(max(0.0, min(1.0, actual_scalar)) * 100))
        return {
            'requested_muted': want_mute,
            'muted': actual_muted,
            'level': actual_level,
            'scalar': actual_scalar,
            'device_name': device_name,
        }
    return _with_com(_write)
