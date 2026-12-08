"""Unit tests for reading the sandbox image from the containerd configuration."""

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.containerd.objects.containerd_config_output import ContainerdConfigOutput

CONFIG = """version = 2
[plugins]
  [plugins."io.containerd.grpc.v1.cri"]
    # sandbox_image = "registry.k8s.io/pause:3.8"
    sandbox_image = "registry.local:9001/registry.k8s.io/pause:3.10.1"
    [plugins."io.containerd.grpc.v1.cri".containerd]
      pause_threshold = 0.02
"""


def test_sandbox_image_is_read_and_comments_are_ignored():
    """The sandbox_image setting is read, and a commented out setting is not."""
    assert ContainerdConfigOutput(CONFIG).get_sandbox_image() == "registry.local:9001/registry.k8s.io/pause:3.10.1"


def test_list_of_lines_is_parsed_like_text():
    """The output of the ssh layer, a list of lines, is parsed like the text."""
    assert ContainerdConfigOutput(CONFIG.splitlines(keepends=True)).get_sandbox_image() == "registry.local:9001/registry.k8s.io/pause:3.10.1"


@pytest.mark.parametrize("config", ["version = 2\n", 'sandbox_image = "a:1"\nsandbox_image = "b:2"\n'])
def test_missing_or_repeated_sandbox_image_is_reported(config):
    """A configuration without a sandbox image, or with more than one, is reported instead of guessing."""
    with pytest.raises(KeywordException):
        ContainerdConfigOutput(config).get_sandbox_image()
