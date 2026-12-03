from keywords.cloud_platform.cgroup.object.cgroup_lines_output import CgroupLinesOutput


class CgroupSubtreeControlOutput(CgroupLinesOutput):
    """Parses the content of a cgroup.subtree_control file, e.g. "cpuset cpu io memory pids"."""

    def get_controllers(self) -> list[str]:
        """Get the controllers enabled for the children of the cgroup directory.

        Returns:
            list[str]: Whole controller names, in file order.
        """
        return " ".join(self.get_lines()).split()
