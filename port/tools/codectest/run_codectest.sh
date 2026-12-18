#!/bin/bash
# Run CodecTest over media files already on the box: every file with the system's default decoder
# and with each other decoder that claims its MIME type.
# usage: ADB_SERIAL=<serial of the box> run_codectest.sh <dir on the box, e.g. /sdcard/codec>
#        e.g. ADB_SERIAL=192.168.1.123:5555 (tools/box_adb.sh: always adb -s, model checked first)
source "$(dirname "$0")/../box_adb.sh"
box_check || exit 1
DIR="$1"
adb logcat -c
adb shell am start -W -n ru.rombica.codectest/.TestActivity --es list 1 >/dev/null
sleep 2
codecs=$(adb logcat -d -s CODECTEST | sed -n 's/.*CODEC \([^ ]*\) \(.*\)/\2 \1/p' | tr -d '\r')
run() {   # run <file> [codec]
    adb logcat -c
    adb shell am start -W -n ru.rombica.codectest/.TestActivity --es file "$1" ${2:+--es codec "$2"} >/dev/null
    for _ in $(seq 1 70); do
        r=$(adb logcat -d -s CODECTEST | grep -m1 RESULT) && break
        sleep 1
    done
    echo "${r#*RESULT }" | tr -d '\r'
    adb shell am force-stop ru.rombica.codectest
    sleep 1
}
for f in $(adb shell ls "$DIR" | tr -d '\r'); do
    run "$DIR/$f"
    mime=$(adb logcat -d -s CODECTEST | grep -m1 RESULT | grep -o 'mime=[^ ]*' | cut -d= -f2 | tr -d '\r')
    [ -n "$mime" ] || continue
    for c in $(echo "$codecs" | awk -v m="$mime" '$1==m {print $2}'); do
        case "$c" in *.secure) continue ;; esac
        run "$DIR/$f" "$c"
    done
done
