# Field notes

Sanitized lessons from Orange Pi Zero 2W / H618 Android image work:

- The official Android image may be a PhoenixSuite/PhoenixCard container, not a
  raw SD image.
- PhoenixCard writes multiple firmware members to fixed LBAs, including boot ROM
  payloads before the GPT partition area.
- Useful markers include `eGON` in boot0, `sunxi-package` in the boot package,
  `ANDROID!` in boot/vendor_boot, and Android sparse magic in sparse payloads.
- `sys_partition.fex` maps logical partition names to firmware payload files.
- `sunxi_gpt.fex` can provide the GPT layout used by PhoenixCard.
- UART is essential when a board only shows LEDs or a blank HDMI signal.
