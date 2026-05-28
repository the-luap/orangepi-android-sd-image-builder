# Safety notes

These tools operate on firmware images and can produce a disk image intended for
an SD card. They do not write to a physical disk by themselves.

If you choose to burn the output image:

- never guess the target disk;
- use `diskutil list` on macOS or `lsblk` on Linux;
- write to the whole disk (`/dev/rdiskN`, `/dev/sdX`), not a partition;
- unplug other removable drives when possible;
- expect all data on the target media to be destroyed;
- keep UART/debug console access available for boot diagnosis.

Do not upload or commit proprietary vendor firmware images, extracted blobs,
private logs, credentials, or device-specific secrets.
