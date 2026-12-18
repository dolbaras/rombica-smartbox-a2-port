# Source this file from every script that talks to the box over adb:
#   source "$(dirname "$0")/box_adb.sh"            # (path relative to the script)
#
# Device isolation (~/Рабочий стол/DEV/DEVICE-ISOLATION.md): this project works only with its own
# box. Several devices may be attached to the PC (other projects), and a bare `adb ...` either
# fails with "more than one device" or silently takes the only visible one. So:
#   * ADB_SERIAL must be set for the run, e.g.   ADB_SERIAL=192.168.1.123:5555 port/tools/adb_update.sh ...
#     (do NOT export it in the shell profile: it would silently switch every project);
#   * `adb` below always runs with -s "$ADB_SERIAL";
#   * box_check refuses to go on unless that serial is online AND reports the model of the box
#     (ro.product.model = SmartBox_A2). Call it before anything that writes, reboots or removes.
: "${ADB_SERIAL:?set ADB_SERIAL to the adb serial of the box of this project, for example ADB_SERIAL=192.168.1.123:5555, see DEVICE-ISOLATION.md in the DEV folder}"
BOX_MODEL="SmartBox_A2"

adb() { command adb -s "$ADB_SERIAL" "$@"; }

box_check() {
    local state model
    case "$ADB_SERIAL" in *:*) command adb connect "$ADB_SERIAL" >/dev/null 2>&1 || true ;; esac
    state=$(command adb devices | awk -v s="$ADB_SERIAL" '$1 == s { print $2 }')
    [ "$state" = device ] || { echo "STOP: $ADB_SERIAL is not online in adb (state: ${state:-absent})"; return 1; }
    model=$(adb shell getprop ro.product.model 2>/dev/null | tr -d '\r')
    [ "$model" = "$BOX_MODEL" ] || {
        echo "STOP: $ADB_SERIAL reports model '${model}', not '$BOX_MODEL': this is not the box of this project"; return 1; }
}
