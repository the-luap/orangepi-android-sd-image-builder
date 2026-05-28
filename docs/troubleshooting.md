# Troubleshooting

## `Missing tools/sunxi-fw/sunxi-fw`

Build or install `sunxi-fw` and place/symlink it at `tools/sunxi-fw/sunxi-fw`.
The builder uses it to extract named members from the PhoenixSuite container.

## Board powers on but no picture

That symptom is too coarse to diagnose from HDMI/LED alone. Capture UART at
115200 8N1 and check whether Boot0, U-Boot, kernel, or Android userspace is the
first failing stage.

## Etcher/dd of the vendor `.img` does not boot

For these images, the vendor `.img` is likely a PhoenixSuite container, not a raw
SD-card image. Inspect it with `analyze_allwinner_android_image.sh` and look for
Allwinner/Phoenix metadata such as `boot0_sdcard.fex`, `boot_package.fex`,
`sunxi_gpt.fex`, and `sys_partition.fex`.

## Android sparse payloads

Some partition payloads are Android sparse images. The builder expands those while
writing. If a `super` partition still begins with sparse magic (`0xed26ff3a`) in
the final raw image, that is wrong for a raw SD image.
