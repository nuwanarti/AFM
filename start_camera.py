"""Launch the optional lab USB camera helper, or the S-EYE window helper in a desktop session."""
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
    from afm.camera_bridge import main
    main()
