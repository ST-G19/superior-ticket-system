"""Build, reset, and start the local Docker Compose experiment environment."""
import argparse
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("reset", "start", "stop"))
    parser.add_argument("--scenario", choices=("race", "limit", "limit-held", "cancel", "spike"))
    for name in ("users", "shows", "seats"):
        parser.add_argument(f"--{name}", type=int)
    parser.add_argument("--load-stopped", action="store_true")
    args = parser.parse_args()
    options = {name: getattr(args, name) for name in ("scenario", "users", "shows", "seats")}
    if args.action == "reset" and not args.load_stopped:
        parser.error("Stop the load and wait for all requests to finish before using --load-stopped.")
    if args.action != "reset" and (args.load_stopped or any(value is not None for value in options.values())):
        parser.error("Scenario, counts and --load-stopped apply only to reset.")

    env = os.environ.copy()
    if hasattr(os, "getuid"):
        env["SUPERIOR_TEST_UID"] = str(os.getuid())
        env["SUPERIOR_TEST_GID"] = str(os.getgid())

    def compose(*command):
        subprocess.run(["docker", "compose", "-p", "superior-ticket-experiment",
                        "-f", "compose.test.yaml", *command],
                       cwd=ROOT, env=env, check=True)

    try:
        if args.action == "stop":
            compose("stop", "app")
            return 0
        if args.action == "reset":
            env["SUPERIOR_TEST_GIT_COMMIT"] = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
            ).strip()
            status = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
            env["SUPERIOR_TEST_GIT_DIRTY"] = "1" if status.strip() else "0"
            (ROOT / "artifacts").mkdir(exist_ok=True)
            compose("stop", "app")
            compose("up", "-d", "--wait", "db")
            compose("build", "app")
            compose("run", "--rm", "--no-deps", "-T", "app", "python", "manage.py", "reset_test_data",
                    "--check-only", "--load-stopped")
            compose("run", "--rm", "--no-deps", "-T", "app", "python", "manage.py", "migrate")
            reset_args = [f"--{name}={value}" for name, value in options.items() if value is not None]
            compose("run", "--rm", "--no-deps", "-T", "app", "python", "manage.py", "reset_test_data",
                    "--load-stopped", *reset_args)
        compose("up", "-d", "--wait", "app")
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Test environment command failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
