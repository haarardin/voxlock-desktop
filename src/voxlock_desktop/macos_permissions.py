"""Native microphone authorization via Apple's AVFoundation (macOS only)."""
from __future__ import annotations

from collections.abc import Callable


def microphone_status() -> str:
    import AVFoundation as av
    status = av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeAudio)
    if status == av.AVAuthorizationStatusAuthorized:
        return "granted"
    if status == av.AVAuthorizationStatusNotDetermined:
        return "undetermined"
    # Restricted/denied/unknown must fail closed.
    return "denied"


def request_microphone(callback: Callable[[bool], None]) -> None:
    import AVFoundation as av
    # Called on the GUI thread; Apple's completion handler may run on another
    # thread. The UI passes a Qt signal emitter, not a QWidget callback.
    av.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
        av.AVMediaTypeAudio, lambda granted: callback(bool(granted))
    )
