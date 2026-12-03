import re

from keywords.cloud_platform.cgroup.object.cgroup_lines_output import CgroupLinesOutput

# A systemd pod slice name ends with -pod<uid>.slice, where the dashes of the pod UID are replaced by underscores.
POD_SLICE_PATTERN = r"-pod[0-9a-f_]+\.slice$"


class CgroupDirectoryListingOutput(CgroupLinesOutput):
    """Parses the entry names of a cgroup directory listing.

    Names are split on whitespace, because the SSH channel can print several names per line in columns.
    """

    def get_names(self) -> list[str]:
        """Get the entry names in the listing.

        Returns:
            list[str]: Entry names, in listing order.
        """
        return [name for line in self.get_lines() for name in line.split()]

    def get_pod_slice_names(self) -> list[str]:
        """Get the pod slice names in the listing.

        Returns:
            list[str]: Names such as k8sinfra_stx-kubepods-burstable-pod<uid>.slice.
        """
        return [name for name in self.get_names() if re.search(POD_SLICE_PATTERN, name)]

    def get_qos_slice_names(self) -> list[str]:
        """Get the slice names in the listing that are not pod slices.

        Under a kubepods slice these are the QoS slices, such as the burstable and besteffort slices.

        Returns:
            list[str]: Slice names that are not pod slices.
        """
        return [name for name in self.get_names() if name.endswith(".slice") and not re.search(POD_SLICE_PATTERN, name)]
