"""Test security-sensitive platform paths without requiring real hardware."""
import subprocess
import sys
from types import SimpleNamespace

import pytest
from voxlock_desktop import devices


def test_virtual_output_filter():
    assert devices.is_virtual_cable_output("CABLE Input (VB-Audio Virtual Cable)")
    assert devices.is_virtual_cable_output("Voicemeeter Input (VB-Audio)")
    assert not devices.is_virtual_cable_output("Speakers (Realtek(R) Audio)")
    assert not devices.is_virtual_cable_output("Headphones (USB Audio)")
    assert not devices.is_virtual_cable_output("HDMI Output")


def test_windows_does_not_offer_physical_outputs(monkeypatch):
    items = [
        {"name": "Microphone (USB)", "max_input_channels": 1,
         "max_output_channels": 0, "hostapi": 0, "default_samplerate": 48000},
        {"name": "Speakers (Realtek)", "max_input_channels": 0,
         "max_output_channels": 2, "hostapi": 0, "default_samplerate": 48000},
        {"name": "CABLE Input (VB-Audio Virtual Cable)", "max_input_channels": 0,
         "max_output_channels": 2, "hostapi": 0, "default_samplerate": 48000},
    ]
    fake = SimpleNamespace(
        query_devices=lambda index=None: items if index is None else items[index],
        query_hostapis=lambda: [{"name": "Windows WASAPI"}],
        RawInputStream=lambda **kw: pytest.fail("Must reject before capturing audio"),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(devices, "is_windows", lambda: True)
    monkeypatch.setattr(devices, "is_linux", lambda: False)
    assert [x.key for x in devices.list_outputs()] == ["2"]
    with pytest.raises(RuntimeError, match="not speakers"):
        devices.WindowsSession("0", "1").open()


def test_linux_cleanup_when_remap_source_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(devices.shutil, "which", lambda c: "/usr/bin/" + c)
    def pactl(*args):
        calls.append(args)
        if args[:3] == ("list", "short", "sinks"):
            return ""
        if args[:2] == ("load-module", "module-null-sink"):
            return "129"
        if args[:2] == ("load-module", "module-remap-source"):
            raise subprocess.CalledProcessError(1, list(args), "failed")
        if args[:2] == ("unload-module", "129"):
            return ""
        raise AssertionError("unexpected pactl command: " + repr(args))
    monkeypatch.setattr(devices, "_pactl", pactl)
    with pytest.raises(subprocess.CalledProcessError):
        devices.LinuxSession("mock_microphone").open()
    assert ("unload-module", "129") in calls


def test_windows_wdmks_blocking_devices_hidden_and_wasapi_preferred(monkeypatch):
    items = [
        {"name": "CABLE Output (VB-Audio Point)", "max_input_channels": 2,
         "max_output_channels": 0, "hostapi": 0, "default_samplerate": 48000},
        {"name": "Microphone (USB)", "max_input_channels": 1,
         "max_output_channels": 0, "hostapi": 1, "default_samplerate": 48000},
        {"name": "Microphone (USB)", "max_input_channels": 1,
         "max_output_channels": 0, "hostapi": 2, "default_samplerate": 48000},
        {"name": "CABLE Input (VB-Audio Virtual Cable)", "max_input_channels": 0,
         "max_output_channels": 2, "hostapi": 0, "default_samplerate": 48000},
        {"name": "CABLE Input (VB-Audio Virtual Cable)", "max_input_channels": 0,
         "max_output_channels": 2, "hostapi": 2, "default_samplerate": 48000},
    ]
    hostapis = [
        {"name": "Windows WDM-KS"},
        {"name": "MME"},
        {"name": "Windows WASAPI"},
    ]
    fake = SimpleNamespace(
        query_devices=lambda index=None: items if index is None else items[index],
        query_hostapis=lambda: hostapis,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(devices, "is_windows", lambda: True)
    monkeypatch.setattr(devices, "is_linux", lambda: False)
    assert [x.key for x in devices.list_inputs()] == ["2", "1"]
    assert [x.key for x in devices.list_outputs()] == ["4"]
    assert not devices._windows_blocking_host_api_supported("Windows WDM-KS")
    assert devices._windows_blocking_host_api_supported("Windows WASAPI")


def test_windows_wdmks_rejected_before_stream_open(monkeypatch):
    fake = SimpleNamespace(
        query_devices=lambda index: {
            "name": "CABLE Output (VB-Audio Point)",
            "max_input_channels": 1, "max_output_channels": 0,
            "hostapi": 0, "default_samplerate": 48000,
        },
        query_hostapis=lambda: [{"name": "Windows WDM-KS"}],
        RawInputStream=lambda **kwargs: pytest.fail("WDM-KS stream must not be opened"),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    with pytest.raises(RuntimeError, match="microphone passthrough"):
        devices.WindowsSession("0").open()
