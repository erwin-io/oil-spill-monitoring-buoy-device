"""BlueGuard autonomous optical monitoring entry point."""
import sys

if __name__ == "__main__":
    if sys.implementation.name == "micropython":
        from app.monitor import run
        run()
    else:
        print("BlueGuard: run python -m unittest discover -s tests -v for offline checks.")
