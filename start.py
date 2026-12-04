"""Start the compiled application locally; Node is needed only for frontend changes."""
from pathlib import Path
import argparse
import os
import sys
import threading
import webbrowser


def main():
    """Parse launch options, validate an explicitly enabled hardware profile, check
    dependencies, and start the local Uvicorn server. Clear inherited hardware flags so
    a normal launch stays virtual. Optionally open the browser; controller connections
    still require a later API request.
    """
    parser = argparse.ArgumentParser(description="SThJump Studio - AFM simulation and PyLabLib communication")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the application in your browser")
    parser.add_argument("--enable-hardware", action="store_true", help="Allow explicit physical USB communication requests")
    parser.add_argument("--hardware-profile", type=Path, help="Validated JSON controller/channel mapping")
    parser.add_argument("--external-origin", help="Exact HTTPS origin for a private reverse proxy, such as Tailscale Serve")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root / "backend"))
    # CLI is authoritative; inherited environment cannot silently enable physical communication.
    os.environ.pop("AFM_ENABLE_HARDWARE", None)
    os.environ.pop("AFM_HARDWARE_PROFILE", None)
    os.environ.pop('AFM_EXTERNAL_ORIGIN', None)
    if args.external_origin:
        from afm.web_access import external_origin
        try:
            origin, _ = external_origin(args.external_origin)
        except ValueError as error:
            parser.error(str(error))
        os.environ['AFM_EXTERNAL_ORIGIN'] = origin
    if args.enable_hardware:
        if not args.hardware_profile:
            parser.error("--enable-hardware requires --hardware-profile")
        from afm.hardware_config import HardwareProfile
        HardwareProfile.model_validate_json(args.hardware_profile.read_text(encoding="utf-8-sig"))
        os.environ["AFM_ENABLE_HARDWARE"] = "1"
        os.environ["AFM_HARDWARE_PROFILE"] = str(args.hardware_profile.resolve())
    elif args.hardware_profile:
        parser.error("Use --enable-hardware together with --hardware-profile when ready to communicate with controllers")
    try:
        import uvicorn
        import fastapi
        import h5py
    except ImportError as error:
        raise SystemExit(f"Missing dependency: {error}. Run: python -m pip install -r requirements.txt")
    if args.open:
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{args.port}")).start()
    mode = "PyLabLib communication enabled; controllers remain disconnected until Connect is requested." if args.enable_hardware else "Simulation only - physical hardware communication is disabled."
    print(f"SThJump Studio: http://127.0.0.1:{args.port}\n{mode}")
    uvicorn.run("afm.api:create_app", factory=True, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
