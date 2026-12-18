#!/usr/bin/env python3
"""Update the Android partitions of a RUNNING box over adb, sending only the changed blocks.

Developer tool (one-shot flashing, like install_firmware.sh): it needs a root adb (`adb root`;
the images are userdebug) and writes system/vendor/product/odm from the sparse partition files of
an extracted release image (pack/extract_aml_image.py). The bootloader, boot, recovery and
the data partition are never touched.

Device isolation (~/Рабочий стол/DEV/DEVICE-ISOLATION.md): the serial is a required argument, every adb
call uses -s, and before anything else the device must report the model of this project's box.

  flash_delta_adb.py <adb-serial> <extracted-image-dir> <workdir> [--apply] [part ...]

Method: every partition is compared with the image in blocks of 1 MiB (md5 computed on the box);
only the blocks that differ and overlap data the image really writes (RAW/FILL; DONT_CARE areas
are what the Amlogic burn tool skips too) are sent. Without --apply nothing is written (the
patches are not even pushed). With --apply: patches are pushed and checked by md5, written by a
detached script on the box (an adb drop does not stop it), then every written block is read back
(page cache dropped) and compared with the image. Exit status 0 only if all of that matched.
"""
import hashlib, os, struct, subprocess, sys, time

CH = 1 << 20          # compare/transfer unit
BLK = 4096            # sparse block size
TMP = "/data/local/tmp"
BOX_MODEL = "SmartBox_A2"
DEFAULT = ["vendor", "product", "odm", "system"]   # system last: it is the live root file system


def adb(serial, *args, **kw):
    return subprocess.run(["adb", "-s", serial, *args], check=kw.pop("check", True),
                          capture_output=True, text=True, **kw)


def sh(serial, cmd, **kw):
    return adb(serial, "shell", cmd, **kw).stdout


def written_ranges(sparse):
    """[(first_block, n_blocks)] of the RAW/FILL chunks of an Android sparse image."""
    with open(sparse, "rb") as f:
        magic, _, _, fh, _, bs, _, tc, _ = struct.unpack("<IHHHHIIII", f.read(28))
        assert magic == 0xED26FF3A and bs == BLK, "not an Android sparse image with 4K blocks"
        f.seek(fh)
        out, blk = [], 0
        for _ in range(tc):
            t, _, sz, tot = struct.unpack("<HHII", f.read(12))
            f.seek(tot - 12, 1)
            if t in (0xCAC1, 0xCAC2):
                out.append((blk, sz))
            if t != 0xCAC4:
                blk += sz
    return out


def relevant_chunks(ranges, n):
    per = CH // BLK
    rel = [False] * n
    for s, c in ranges:
        for i in range(s // per, min(n, (s + c - 1) // per + 1)):
            rel[i] = True
    return rel


def partition_bytes(serial, part):
    mm = sh(serial, f"ls -lL /dev/block/{part}").replace(",", " ").split()
    major, minor = mm[4], mm[5]
    for line in sh(serial, "cat /proc/partitions").splitlines():
        f = line.split()
        if len(f) == 4 and f[0] == major and f[1] == minor:
            return int(f[2]) * 1024
    raise SystemExit(f"{part}: not found in /proc/partitions")


def box_hashes(serial, part, n, drop_cache=False):
    pre = "sync; echo 3 > /proc/sys/vm/drop_caches; " if drop_cache else ""
    cmd = (f"{pre}i=0; while [ $i -lt {n} ]; do echo \"$i $(dd if=/dev/block/{part} bs={CH} "
           f"skip=$i count=1 2>/dev/null | md5sum | cut -c1-32)\"; i=$((i+1)); done")
    h = {}
    for line in sh(serial, cmd).split("\n"):
        if line.strip():
            i, d = line.split()
            h[int(i)] = d
    assert len(h) == n, f"{part}: got {len(h)} hashes of {n}"
    return h


def main():
    args = [a for a in sys.argv[1:] if a != "--apply"]
    apply_ = "--apply" in sys.argv[1:]
    if len(args) < 3:
        sys.exit(__doc__)
    serial, imgdir, work = args[:3]
    parts = args[3:] or DEFAULT
    if ":" in serial:
        adb(serial, "connect", serial, check=False)
    model = sh(serial, "getprop ro.product.model", check=False).strip()
    if model != BOX_MODEL:
        sys.exit(f"STOP: {serial} reports model {model!r}, not {BOX_MODEL!r}: not the box of this project")
    os.makedirs(work, exist_ok=True)

    plan = {}
    for p in parts:
        sparse = os.path.join(imgdir, f"{p}.PARTITION")
        raw = os.path.join(work, f"{p}.ext4")
        subprocess.run(["simg2img", sparse, raw], check=True)
        size = os.path.getsize(raw)
        dev = partition_bytes(serial, p)
        assert size <= dev and size % CH == 0, f"{p}: image {size} B does not fit the partition {dev} B"
        n = size // CH
        rel = relevant_chunks(written_ranges(sparse), n)
        want = []
        with open(raw, "rb") as f:
            for i in range(n):
                want.append(hashlib.md5(f.read(CH)).hexdigest())
        have = box_hashes(serial, p, n)
        todo = [i for i in range(n) if rel[i] and have[i] != want[i]]
        print(f"{p:8s} partition {dev >> 20} MiB, image {n} MiB, relevant {sum(rel)}, "
              f"to write {len(todo)} MiB", flush=True)
        plan[p] = dict(raw=raw, n=n, rel=rel, want=want, todo=todo)

    total = sum(len(v["todo"]) for v in plan.values())
    if not apply_:
        print(f"dry run: {total} MiB would be written; nothing changed")
        return 0
    if not total:
        print("nothing to write")
        return 0

    # 1. stage the patches and check the transfer
    script = ["#!/system/bin/sh", f"rm -f {TMP}/flash.status"]
    for p, v in plan.items():
        if not v["todo"]:
            continue
        local = os.path.join(work, f"{p}.patch")
        with open(v["raw"], "rb") as src, open(local, "wb") as dst:
            for i in v["todo"]:
                src.seek(i * CH)
                dst.write(src.read(CH))
        remote = f"{TMP}/{p}.patch"
        adb(serial, "push", local, remote)
        md_local = hashlib.md5(open(local, "rb").read()).hexdigest()
        md_box = sh(serial, f"md5sum {remote}").split()[0]
        assert md_local == md_box, f"{p}: patch corrupted in transfer"
        # init (fs_mgr) marks some mounted read-only partitions with BLKROSET (EPERM on write):
        # lift the flag for the write and put it back afterwards
        script.append(f"RO_{p}=$(cat /sys/class/block/{p}/ro); blockdev --setrw /dev/block/{p}")
        for k, i in enumerate(v["todo"]):
            script.append(f"dd if={remote} of=/dev/block/{p} bs={CH} skip={k} seek={i} count=1 "
                          f"2>/dev/null || {{ echo FAIL {p} {i} > {TMP}/flash.status; exit 1; }}")
        script.append(f"[ \"$RO_{p}\" = 1 ] && blockdev --setro /dev/block/{p}")
        print(f"{p}: patch {len(v['todo'])} MiB staged, md5 ok", flush=True)
    script += ["sync", f"echo DONE > {TMP}/flash.status"]
    sp = os.path.join(work, "apply.sh")
    open(sp, "w").write("\n".join(script) + "\n")
    adb(serial, "push", sp, f"{TMP}/apply.sh")

    # 2. write with a detached script
    sh(serial, f"rm -f {TMP}/flash.status")
    adb(serial, "shell", f"setsid nohup sh {TMP}/apply.sh >/dev/null 2>&1 &")
    st = ""
    for _ in range(600):
        time.sleep(2)
        st = sh(serial, f"cat {TMP}/flash.status 2>/dev/null", check=False).strip()
        if st:
            break
    print("write status:", st or "TIMEOUT")
    if st != "DONE":
        return 1

    # 3. read back the written blocks from the disk
    ok = True
    for p, v in plan.items():
        got = box_hashes(serial, p, v["n"], drop_cache=True)
        bad = [i for i in range(v["n"]) if v["rel"][i] and got[i] != v["want"][i]]
        print(f"{p}: read back {sum(v['rel'])} MiB, mismatches {len(bad)}", flush=True)
        ok &= not bad
    sh(serial, f"rm -f {TMP}/*.patch {TMP}/apply.sh {TMP}/flash.status", check=False)
    print("VERIFIED" if ok else "VERIFY FAILED")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
