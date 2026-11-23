"""Platform bundles for dataset selection and recommendation binding.

Each supported platform owns exactly one recommendation mode.  A dataset is
eligible for a platform bundle only when ``dataset.platform.platform_id``
matches the registered platform id.  The registry is deliberately small and
explicit so a future platform cannot silently reuse another platform's user
profiles or recommendation implementation.
"""

from copy import deepcopy


PLATFORMS = {
    "xiaohongshu": {
        "platform_id": "xiaohongshu",
        "name": "小红书",
        "recommendation_mode": "xiaohongshu_public_v2",
        "recommendation_name": "小红书公开机制近似推荐 · v2",
    },
}

DATA_KINDS = {
    "synthetic": "合成数据",
    "real": "课题一真实数据",
}


def platform_config(platform_id):
    """Return an independent registered platform configuration or ``None``."""
    value = PLATFORMS.get(platform_id)
    return deepcopy(value) if value is not None else None


def platform_for_dataset(dataset):
    """Resolve a registered bundle from a validated or raw dataset object."""
    platform = dataset.get("platform") if isinstance(dataset, dict) else None
    platform_id = platform.get("platform_id") if isinstance(platform, dict) else None
    return platform_config(platform_id)


def public_platforms():
    """Return the stable public registry without exposing mutable globals."""
    return [deepcopy(PLATFORMS[key]) for key in sorted(PLATFORMS)]
