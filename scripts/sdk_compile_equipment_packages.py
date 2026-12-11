"""Compile equipment data from inspected declarations in physical .g2mod packages."""

from manager.g2mod_manager.container import ContainerLimits
from manager.g2mod_manager.content_packages import load_package_descriptors
from sdk_compile_equipment_batch import compile_equipment_batch


def compile_equipment_packages(
    package_paths, limits, provider, pickers, loadouts, actor_sources, *,
    profile=None, previous=None, container_limits=ContainerLimits(),
):
    """Return the version adapter's data-only result and verified container identities."""
    descriptors, inspections = load_package_descriptors(package_paths, container_limits=container_limits)
    result = compile_equipment_batch(
        descriptors, limits, provider, pickers, loadouts, actor_sources,
        profile=profile, previous=previous,
    )
    return result, inspections
