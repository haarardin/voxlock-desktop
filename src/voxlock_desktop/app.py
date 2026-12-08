"""VoxLock Desktop entry point with visible, persistent diagnostics."""
from __future__ import annotations

import argparse
import logging
import signal
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .logging_setup import configure_logging, is_diagnostic_logging_enabled
from .model_store import local_model_directory, require_local_model
from .single_instance import SingleInstance
from .ui import MainWindow

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="VoxLock Desktop — local voice isolation")
    parser.add_argument("--debug", action="store_true", help="Enable detailed logs")
    parser.add_argument("--no-tray", action="store_true",
                        help="Disable the system tray while diagnosing UI issues")
    parser.add_argument("--smoke-test", action="store_true",
                        help="Create and close the window automatically (packaging check)")
    parser.add_argument("--smoke-audio", action="store_true",
                        help="Check packaged audio backend imports and enumeration")
    parser.add_argument("--smoke-model", action="store_true",
                        help="Validate and load existing ONNX models without starting the GUI")
    parser.add_argument("--download-model", action="store_true",
                        help="Download pinned model to app-local folder without starting GUI")
    parser.add_argument("--smoke-duration-ms", type=int, default=600,
                        help="Window lifetime in --smoke-test mode (CI only)")
    parser.add_argument("--model-dir", default=None,
                        help="Override destination directory for --download-model")
    args, qt_args = parser.parse_known_args()

    # GUI log ownership follows the per-user single-instance lock. Otherwise
    # launching a second copy would briefly open the same rotating file from
    # two Windows processes and risk rotation conflicts. CLI-only operations
    # are independent of the GUI lock and do not write persistent logs.
    if args.download_model or args.smoke_model or args.smoke_audio:
        configure_logging(debug=args.debug, enabled=False)
    if args.download_model:
        from pathlib import Path
        from .model_download import download_model
        path = Path(args.model_dir) if args.model_dir else local_model_directory()
        marker = path / ".last-download-error.txt"
        try:
            marker.unlink(missing_ok=True)
            result = download_model(path)
            logger.info("App-local VoxLock model is ready: %s", result)
            return
        except Exception as exc:
            logger.exception("Model download failed")
            try:
                path.mkdir(parents=True, exist_ok=True)
                marker.write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
            except OSError:
                logger.warning("Could not write download failure marker: %s", marker)
            raise SystemExit(2) from exc
    if args.smoke_audio:
        from .devices import list_inputs, list_outputs, is_macos
        if is_macos():
            from .macos_permissions import microphone_status
            status = microphone_status()
            if status not in {"granted", "undetermined", "denied"}:
                raise RuntimeError("Unexpected AVFoundation authorization status")
            import sounddevice as sd
            if not any(item["name"].casefold() == "core audio" for item in sd.query_hostapis()):
                raise RuntimeError("Packaged PortAudio has no Core Audio backend")
            if sys.stdout is not None:
                print(f"AVFoundation authorization status: {status}", flush=True)
        inputs, outputs = list_inputs(), list_outputs()
        if sys.stdout is not None:
            print(f"Audio backend ready: {len(inputs)} inputs, {len(outputs)} virtual outputs", flush=True)
        return
    if args.smoke_model:
        try:
            model_dir = require_local_model()
            import voxlock
            model = voxlock.VoxLock(model_dir=str(model_dir), precision="int8", threads=1)
            # Exercise both ONNX sessions with synthetic audio; no microphone.
            import numpy as np
            t = np.arange(4 * 16000, dtype=np.float32) / 16000
            sample = (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
            stream = model.stream(sample)
            result = stream.push(sample[:16000])
            if not np.all(np.isfinite(result)) or not len(result):
                raise RuntimeError("Model inference smoke test returned invalid audio")
            # Verify real upstream push/flush behavior with the fixed-delay gate.
            from .activity import (
                ActivityGatedStream, BLOCK, HANGOVER_BLOCKS, LOOKAHEAD_BLOCKS,
                OUTPUT_DELAY_BLOCKS,
            )
            gate = ActivityGatedStream(model.stream(sample))
            silence = np.zeros(BLOCK, dtype=np.float32)
            voiced = sample[:BLOCK]
            cycle = [silence] * 5 + [voiced] * 8 + [silence] * 25
            outputs = []
            for _ in range(2):
                for block in cycle:
                    output = gate.push(block)
                    if output.shape != (BLOCK,) or not np.all(np.isfinite(output)):
                        raise RuntimeError("Activity gate output contract failed")
                    outputs.append(output)
                if gate.state != "sleep" or np.any(output):
                    raise RuntimeError("Activity gate failed to return to silence")
            if gate.wakeups != 2 or gate.flushes != 2 or gate.active_blocks >= gate.tick:
                raise RuntimeError("Activity gate did not skip quiet inference")

            # Independent reference: explicitly segment the known stimulus,
            # preserve the same enrolled voice and LSTM, and compare the
            # actual waveform on its expected fixed-delay timeline.
            reference = model.stream(sample)
            expected = np.zeros(len(outputs) * BLOCK, dtype=np.float32)
            first = 5 - LOOKAHEAD_BLOCKS
            stop = 5 + 8 + HANGOVER_BLOCKS - 1 - LOOKAHEAD_BLOCKS
            for i in range(2):
                pieces = [reference.push(block) for block in cycle[first:stop]]
                pieces.append(reference.flush())
                segment = np.concatenate(pieces)
                if len(segment) != (stop - first) * BLOCK:
                    raise RuntimeError("Reference segment length mismatch")
                offset = (i * len(cycle) + first + OUTPUT_DELAY_BLOCKS) * BLOCK
                expected[offset:offset + len(segment)] = segment
            actual = np.concatenate(outputs)
            if not np.allclose(actual, expected, atol=1e-5, rtol=1e-4):
                raise RuntimeError("Activity gate output differs from the reference segments")
            if sys.stdout is not None:
                print(f"Activity gate smoke passed: duty={gate.duty_cycle:.1%}, wakes={gate.wakeups}", flush=True)

            # A bounded, synthetic quiet-period CPU comparison is informative
            # only; hardware/OS scheduling differences must not fail the build.
            import time
            idle_model = model.stream(sample)
            idle_gate = ActivityGatedStream(model.stream(sample))
            start = time.process_time()
            for _ in range(100):
                idle_model.push(silence)
            idle_model.flush()
            continuous_cpu = time.process_time() - start
            start = time.process_time()
            for _ in range(100):
                if np.any(idle_gate.push(silence)):
                    raise RuntimeError("Quiet gate produced non-silent audio")
            gated_cpu = time.process_time() - start
            if idle_gate.active_blocks or idle_gate.flushes:
                raise RuntimeError("Quiet gate invoked the model")
            if sys.stdout is not None:
                print(f"Synthetic 4s silence CPU: continuous={continuous_cpu:.4f}s, "
                      f"balanced={gated_cpu:.4f}s (processing only)", flush=True)
            logger.info("Offline ONNX model loaded successfully: %s", model_dir)
            if sys.stdout is not None:
                print(f"ONNX inference smoke passed: {len(result)} finite samples", flush=True)
            return
        except Exception:
            logger.exception("Offline ONNX model startup failed")
            raise

    try:
        app = QApplication([sys.argv[0], *qt_args])
        app.setApplicationName("VoxLock Desktop")
        app.setOrganizationName("VoxLock")
        app.setQuitOnLastWindowClosed(False)
        single = SingleInstance()
        try:
            try:
                acquired = single.acquire()
            except (OSError, RuntimeError) as exc:
                logger.exception("Could not verify VoxLock single-instance ownership")
                QMessageBox.critical(
                    None, "VoxLock Desktop — Startup Error",
                    f"VoxLock cannot verify that another instance is not running.\n\n"
                    f"{exc}\n\nThe application will not start a duplicate instance."
                )
                return
            if not acquired:
                logger.info("Second GUI instance blocked; activating existing window")
                single.activate_existing()
                return
            # We are the only GUI process now. The second-launch path
            # never opens or rotates another running GUI's logfile.
            configure_logging(debug=args.debug, enabled=is_diagnostic_logging_enabled())
            logger.info("Starting application; Qt options: %s", qt_args)
            # Keep the lock alive through the entire native Qt event loop;
            # it must not be a temporary object or disappear during startup.
            app._single_instance = single
            window = MainWindow(
                enable_tray=not (args.no_tray or args.smoke_test),
                debug_logging=args.debug,
            )
            single.listen(window._show_from_tray)
            window.show()
            logger.info("Window shown (visible=%s, tray_enabled=%s)",
                        window.isVisible(), not args.no_tray)
            app.aboutToQuit.connect(lambda: logger.info("Qt event loop exiting"))

            # Pump Python signal delivery while Qt waits in the native event loop.
            signal.signal(signal.SIGINT, lambda signum, frame: window.quit_app())
            timer = QTimer(app)
            timer.timeout.connect(lambda: None)
            timer.start(200)
            app._sigint_pump = timer
            if args.smoke_test:
                QTimer.singleShot(max(100, args.smoke_duration_ms), window.quit_app)
            sys.exit(app.exec())
        finally:
            single.release()
    except Exception:
        logger.exception("Fatal error during application startup")
        raise


if __name__ == "__main__":
    main()
