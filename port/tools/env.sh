# Source this file: sets up paths for the Amlogic USB tools in this folder.
#   source "$(dirname "$0")/env.sh"
TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(cd "$TOOLS/../.." && pwd)"
export PYTHONPATH="$TOOLS/pylib${PYTHONPATH:+:$PYTHONPATH}"
UPDATE="$TOOLS/bin/update"          # Amlogic USB burning CLI (khadas/utils, needs libusb-0.1)
DATAS="$TOOLS/datas"                 # usbbl2runpara_*.bin parameter blobs for BL2 USB boot
BACKUP="${BACKUP:-$PROJECT/backup/vplt_working_2026-09-29}"   # own eMMC backup (restore_vplt_bootloader.sh)
STOCK="$TOOLS/stock_vplt"            # DDR.USB / UBOOT.USB / bootloader / _aml_dtb from VPLT image

# Device isolation (~/Рабочий стол/DEV/DEVICE-ISOLATION.md, rule 7): the Amlogic USB tools take the
# first Amlogic device they find (USB id 1b8e:*), whoever owns it. Several attached = refuse. With
# exactly one attached it must be this project's box: unplug other Amlogic devices first.
only_one_amlogic_usb() {
    local n; n=$(lsusb -d 1b8e: 2>/dev/null | wc -l)
    [ "$n" -le 1 ] || { echo "STOP: $n Amlogic USB devices are attached (lsusb -d 1b8e:); the tools would pick any of them. Unplug all but this project's box."; exit 1; }
}
