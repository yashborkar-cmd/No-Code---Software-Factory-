"""Pre-pull the sandbox images of the enabled language profiles.

    python scripts/pull_images.py            pull what is missing
    python scripts/pull_images.py --list     print the image names only (no Docker needed)

Which profiles count as enabled follows `features.java_profile` and `features.csharp_profile`
in `config/policy.yaml` (the same rule the sandbox uses). Pulls go through the sandbox broker
class, the only code that talks to Docker.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from factory.core.policy import PolicyStore
from factory.core.settings import get_settings
from factory.sandbox.profiles import LanguageRegistry


def enabled_images(config_dir: Path | str | None = None) -> list[str]:
    """Images of every enabled profile (default, version template examples excluded), sorted
    and without duplicates."""
    settings = get_settings()
    config_dir = Path(config_dir or settings.factory_config_dir)
    policy = PolicyStore(config_dir / "policy.yaml").get()
    registry = LanguageRegistry(config_dir, policy.features)
    images: set[str] = set()
    for profile_id in registry.ids():
        profile = registry.get(profile_id)
        images.add(profile.image)
        images.update(pm.image for pm in profile.package_managers if getattr(pm, "image", None))
    return sorted(images)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print the image names and exit")
    parser.add_argument("--config-dir", default=None)
    args = parser.parse_args(argv)
    images = enabled_images(args.config_dir)
    if args.list:
        print("\n".join(images))
        return 0
    from factory.core.errors import SandboxUnavailable
    from factory.sandbox.broker import DockerBroker

    broker = DockerBroker(timeout_s=900)
    try:
        broker.ping()
    except SandboxUnavailable as exc:
        print(f"Docker is not available, nothing pulled: {exc}", file=sys.stderr)
        return 1
    failed = 0
    for image in images:
        print(f"pulling {image} ...", flush=True)
        try:
            broker.ensure_image(image)
        except Exception as exc:
            failed += 1
            print(f"  FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
    print(f"{len(images) - failed}/{len(images)} images ready")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
