#!/usr/bin/env python3
"""Build the Rombica SmartBox A2 DTB of one board revision from the SlimBOX gxl_p212_1g DTB.

The A2 exists in two revisions on the same PCB ("S905X_EMCP_V12": same pins, LPDDR3, LED, Wi-Fi
power/IRQ pins as the p212 reference board), told apart by the stock firmware:

  vplt     VPLT-02.A7 (2023): Amlogic S905L2 = GXLX, board p271 ("gxlx" platform), Mali-450 MP2,
           AP6181 Wi-Fi without Bluetooth. Built from the stock VPLT DTB.
  vpm0822  FW_Smart_Box_A2_221031 (2022, chassis VPM0822): plain S905X = GXL, board p212
           (A95X_R2, Mali-450 MP3). Same SoC family as SlimBOX's base image, so most of the
           SlimBOX p212 DTB is used as it is. NOT tested on hardware (no such box at hand).

Pin numbers need no remapping (the GPIO numbers of the stock DTBs differ only by the +3 shift of
GPIOH_* on GXLX). Only the differences below, taken from the stock DTB of the revision, are applied.

usage: make_board_dtb.py <vplt|vpm0822> <slimbox_multi_dtb> <stock_dtb_or_multi_dtb> <out_dir>
Writes board.dtb, board.dts and _aml_dtb.img (AML_ multi-DTB, same layout as the SlimBOX input).
"""
import struct
import sys

import fdt

AO_GPIO_PHANDLE = 0x57
ALIGN = 2048
MAX_DTB_AREA = 0x40000

# Multi-DTB entry names (platform, variant) of every revision. U-Boot picks "gxl_<platform>_<ram>":
#  p271 = our U-Boot (board gxl_p271_v1, used for both revisions: its GXLX code is added next to
#         the GXL cases, so on a GXL chip it takes the GXL paths);
#  p212 = the stock U-Boot of the box, running the installer (disk_initial reads the DTB by its
#         own aml_dt: VPLT has 1 GB only, a VPM0822 box may have 1 GB or 2 GB).
REVISIONS = {
    'vplt': dict(model='Rombica Smart Box A2 (S905L2 p271)',
                 names=[('p271', '1g'), ('p271', '2g'), ('p212', '1g')]),
    'vpm0822': dict(model='Rombica Smart Box A2 (S905X p212)',
                    names=[('p271', '1g'), ('p271', '2g'), ('p212', '1g'), ('p212', '2g')]),
}


def set_prop(node, cls, name, *values):
    node.remove_property(name)
    node.append(cls(name, *values))


def max_phandle(node):
    ph = node.get_property('phandle')
    best = ph.value if ph is not None else 0
    for child in node.nodes:
        best = max(best, max_phandle(child))
    return best


def add_remote_maps(tree, stock):
    """Append the stock VPLT IR keymaps (incl. the Rombica cs918 remote, customcode 0x4040)."""
    maps = tree.get_node('/custom_maps')
    count = maps.get_property('mapnum').value
    phandle = max_phandle(tree.root)
    for src in stock.get_node('/custom_maps').nodes:
        phandle += 1
        node = fdt.Node(f'map_{count}')
        for name in ('mapname',):
            node.append(fdt.PropStrings(name, *src.get_property(name).data))
        for name in ('customcode', 'release_delay', 'size', 'keymap'):
            node.append(fdt.PropWords(name, *src.get_property(name).data))
        node.append(fdt.PropWords('phandle', phandle))
        maps.append(node)
        maps.append(fdt.PropWords(f'map{count}', phandle))
        count += 1
    set_prop(maps, fdt.PropWords, 'mapnum', count)


def patch(rev, tree, stock):
    root = tree.root
    vplt = rev == 'vplt'
    add_remote_maps(tree, stock)
    set_prop(root, fdt.PropStrings, 'model', REVISIONS[rev]['model'])

    if vplt:
        # AP6181 (BCM43362) OOB interrupt is active-high on this board (stock DTB). The
        # vpm0822 stock DTB has GPIO_IRQ_LOW like SlimBOX's (AP6212): left as it is.
        wifi = tree.get_node('/wifi')
        set_prop(wifi, fdt.PropStrings, 'irq_trigger_type', 'GPIO_IRQ_HIGH')

        # No Bluetooth on AP6181; stock DTB keeps bt-dev disabled. (vpm0822: its stock DTB
        # enables bt-dev, left as SlimBOX has it; Android declares Bluetooth unavailable anyway,
        # see vendor/overlay/etc/permissions/rombica_no_bluetooth.xml.)
        set_prop(tree.get_node('/bt-dev'), fdt.PropStrings, 'status', 'disabled')

    # Front LED: one bi-colour LED on the sysled pin (GPIODV_24): high = blue, low = red,
    # input = off (BL30 drives it red in standby). Our kernel's sysled driver exposes
    # sysled:blue and sysled:red; kernels without that support ignore the property.
    # (Same PCB in both revisions: the stock DTBs use the same pin, GPIO 76 / 73 = GPIODV_24.)
    set_prop(tree.get_node('/sysled'), fdt.PropStrings, 'led_bicolor', 'blue', 'red')

    # GPIOH_6..9 carry the I2S output (stock DTB: audio_pin). The p212 DTB lets the JTAG driver
    # claim them ("select = apao"), so the sound card's I2S pinmux failed at boot. No JTAG here.
    set_prop(tree.get_node('/jtag'), fdt.PropStrings, 'status', 'disabled')

    if vplt:
        # SD/eMMC controllers: eMMC and microSD use the GXLX variant (as the stock DTB).
        for path in ('/emmc@d0074000', '/sd@d0072000'):
            set_prop(tree.get_node(path), fdt.PropStrings, 'compatible', 'amlogic, meson-mmc-gxlx')
        set_prop(tree.get_node('/vdac'), fdt.PropStrings, 'compatible', 'amlogic, vdac-gxlx')

        # microSD: high speed (50 MHz) like the stock DTB.
        set_prop(tree.get_node('/sd@d0072000'), fdt.PropWords, 'max-frequency', 50000000)
        set_prop(tree.get_node('/sd@d0072000/sd'), fdt.PropWords, 'f_max', 50000000)

    # eMMC in the eMCP package: stock kernel uses HS200 only, no HS400.
    set_prop(tree.get_node('/emmc@d0074000/emmc'), fdt.PropStrings, 'caps2', 'MMC_CAP2_HS200')
    if not vplt:
        # the vpm0822 stock DTB also caps the eMMC clock at 50 MHz (VPLT: 100 MHz, left as is)
        set_prop(tree.get_node('/emmc@d0074000/emmc'), fdt.PropWords, 'f_max', 50000000)

    # Two keys on GPIOAO_2 (reset button in AV jack) and GPIOAO_6, as in stock DTB.
    keys = tree.get_node('/gpio_keypad')
    set_prop(keys, fdt.PropWords, 'key_num', 2)
    set_prop(keys, fdt.PropStrings, 'key_name', 'power', 'power2')
    set_prop(keys, fdt.PropWords, 'key_code', 116, 116)
    set_prop(keys, fdt.PropWords, 'key-gpios', AO_GPIO_PHANDLE, 2, 0, AO_GPIO_PHANDLE, 6, 0)

    if vplt:
        # Chip id: cpu_version stays at the fused id register (AO_SEC_SD_CFG8); our kernel knows
        # GXLX (S905L2) as a GXL-family SoC (port/kernel/patches).

        # S905L2 has a Mali-450 MP2 (S905X: MP3). With num_of_pp=3 the driver touches the missing
        # PP2 and dies with "external abort on non-linefetch". Take the PP layout from the stock
        # DTB (it names the default clock def_clock; kernel 4.9 reads def_clk). The vpm0822 board
        # has the S905X with MP3, as in SlimBOX's DTB: left as it is.
        mali, smali = tree.get_node('/mali@d00c0000'), stock.get_node('/mali')
        for name in ('num_of_pp', 'sc_mpp', 'pmu_domain_config', 'tbl', 'interrupts'):
            set_prop(mali, fdt.PropWords, name, *smali.get_property(name).data)
        set_prop(mali, fdt.PropStrings, 'interrupt-names',
                 *smali.get_property('interrupt-names').data)
        set_prop(mali, fdt.PropWords, 'def_clk', *smali.get_property('def_clock').data)


def aml_dt_field(text):
    """Encode a multi-DTB name field: 16 bytes, space padded, every 32-bit word byte-reversed."""
    raw = text.ljust(16).encode()
    return b''.join(raw[i:i + 4][::-1] for i in range(0, 16, 4))


def load_stock(path):
    """The stock DTB of the revision: one plain DTB (VPLT) or an AML_ multi-DTB (VPM0822, 1g)."""
    raw = open(path, 'rb').read()
    if raw[:4] == b'AML_':
        off, size = struct.unpack('<II', raw[12 + 48:12 + 56])
        raw = raw[off:off + size]
    return fdt.parse_dtb(raw)


def main():
    rev, src, stock_path, out = sys.argv[1:5]
    assert rev in REVISIONS, 'revision must be one of %s' % ', '.join(REVISIONS)
    stock = load_stock(stock_path)
    multi = bytearray(open(src, 'rb').read())
    assert multi[:4] == b'AML_', 'expected AML_ multi-DTB'
    version, count = struct.unpack('<II', multi[4:12])
    assert version == 2
    entries = []
    for i in range(count):
        o = 12 + i * 56
        entries.append((o, *struct.unpack('<II', multi[o + 48:o + 56])))

    first_off, first_size = entries[0][1], entries[0][2]
    tree = fdt.parse_dtb(bytes(multi[first_off:first_off + first_size]))
    patch(rev, tree, stock)
    dtb = tree.to_dtb(version=17)

    open(f'{out}/board.dtb', 'wb').write(dtb)
    open(f'{out}/board.dts', 'w').write(tree.to_dts())

    # The same DTB for every entry (U-Boot picks the entry by aml_dt). Rebuild the container with
    # the entry names of the revision (REVISIONS), re-laying out the slots for the new size. An
    # entry beyond the SlimBOX ones is a copy of the first.
    names = REVISIONS[rev]['names']
    template = bytes(multi[entries[0][0]:entries[0][0] + 56])
    slot = -(-len(dtb) // ALIGN) * ALIGN
    n = len(names)
    header = bytearray(multi[:12 + min(count, n) * 56])
    header[8:12] = struct.pack('<I', n)
    header += b''.join(template for _ in range(n - count)) if n > count else b''
    data_start = first_off
    image = bytearray(data_start + slot * n)
    for i, (platform, variant) in enumerate(names):
        o = 12 + i * 56
        if i >= count:
            assert header[o:o + 56] == template
        assert header[o + 16:o + 32] == aml_dt_field('p212')
        header[o + 16:o + 32] = aml_dt_field(platform)
        header[o + 32:o + 48] = aml_dt_field(variant)
        off = data_start + i * slot
        struct.pack_into('<II', header, o + 48, off, slot)
        image[off:off + len(dtb)] = dtb
    image[:len(header)] = header
    assert len(image) <= MAX_DTB_AREA, '_aml_dtb larger than U-Boot DTB area'
    open(f'{out}/_aml_dtb.img', 'wb').write(image)
    print(f'{rev}: board.dtb {len(dtb)} bytes, _aml_dtb.img {len(image)} bytes ({n} entries, slot {slot})')


if __name__ == '__main__':
    main()
