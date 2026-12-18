"""Unit tests for image discovery in ImageListOutput."""

from unittest.mock import patch

from keywords.openstack.resources.images.object.image_list_output import ImageListOutput


def make_output(raw_images: list) -> ImageListOutput:
    """Build an ImageListOutput from raw image dicts.

    Args:
        raw_images (list): Image dicts as the OpenStack SDK returns them.

    Returns:
        ImageListOutput: Output under test.
    """
    return ImageListOutput(raw_images)


@patch("keywords.openstack.resources.images.object.image_list_output.get_logger")
def test_discover_image_skips_an_image_without_a_name(_logger) -> None:
    """Verify an active image with no name does not stop discovery of the cirros image."""
    output = make_output(
        [
            {"id": "unnamed", "name": None, "status": "active", "size": 10},
            {"id": "cirros-id", "name": "cirros", "status": "active", "size": 20},
        ]
    )
    assert output.discover_image().get_id() == "cirros-id"


@patch("keywords.openstack.resources.images.object.image_list_output.get_logger")
def test_discover_image_falls_back_to_the_smallest_when_only_unnamed_images(_logger) -> None:
    """Verify discovery still returns the smallest active image when no image has a name."""
    output = make_output(
        [
            {"id": "big", "name": None, "status": "active", "size": 30},
            {"id": "small", "name": None, "status": "active", "size": 10},
        ]
    )
    assert output.discover_image().get_id() == "small"
