"""Private, deterministic single-object delivery. Run pack / upload / verify in sequence."""

from gate import *
import sys

PACK = W / "evidence.tar.gz"
INDEX = "MEMBER_SHA256.json"


def encode(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False, indent=2).encode()


def digest(files):
    return {k: sha(v) for k, v in files.items()}


def collect():
    z = read(W / "joined.json")
    assert z["states"] == check()
    files = {
        "private/line_labels.json": (W / "lines.json").read_bytes(),
        "private/trajectories.json": encode(z),
    }
    for p in R.iterdir():
        if p.name not in ("delivery_archive.json", "final_process_shutdown.json"):
            files["report/" + p.name] = p.read_bytes()
    h = read(R / "h_regression_anatomy.json")
    for part, states in [
        ("g", [s["g"] for s in z["states"]]),
        ("retained_h", [s["h"] for s in z["states"]]),
        ("h", [z["trees"][a["tree_sha256"]] for a in h["assets"]]),
    ]:
        for i, s in enumerate(states):
            for p, v in s.items():
                files[f"{part}/{i}/" + p] = v.encode()
            if i:
                files[f"{part}/{i - 1}-{i}.diff"] = diff(states[i - 1], s)
                files[f"{part}/base-{i}.diff"] = diff(states[0], s)
    assert len(files["g/base-3.diff"]) == 16499
    for key in files:
        assert ".." not in key and not key.startswith("/")
    return files


def pack():
    members = collect()
    members[INDEX] = encode(digest(members))
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for k, v in sorted(members.items()):
            entry = tarfile.TarInfo(k)
            entry.size = len(v)
            entry.mode = 0o600
            t.addfile(entry, io.BytesIO(v))
    PACK.write_bytes(gzip.compress(out.getvalue(), compresslevel=6, mtime=0))
    print(PACK.stat().st_size, sha(PACK.read_bytes()), len(members))


def verify_bytes(b):
    expected = collect()
    index = encode(digest(expected))
    expected[INDEX] = index
    with tar(b) as t:
        assert t.getnames() == sorted(expected)
        for k, v in expected.items():
            assert sha(data(t, k)) == sha(v)
    return dict(
        member_count=len(expected),
        verified_members=len(expected),
        member_index_sha256=sha(index),
        all_members_match=True,
    )


def transfer(upload):
    b = PACK.read_bytes()
    verify_bytes(b)
    cli = "/usr/local/bin/ossutil"
    if upload:
        subprocess.run(
            [cli, "cp", str(PACK), TARGET, "--output-dir", str(W)],
            input=b"n\n",
            check=True,
            timeout=240,
            cwd=W,
        )
    raw = subprocess.check_output(
        [cli, "cat", TARGET, "--read-timeout", "180"], timeout=300, cwd=W
    )
    assert raw[: len(b)] == b
    assert not raw[len(b) :] or re.fullmatch(
        rb"\s*[0-9.]+\(s\) elapsed\s*", raw[len(b) :]
    )
    remote = raw[: len(b)]
    receipt = dict(
        uri=TARGET,
        bytes=len(b),
        sha256=sha(b),
        readback_sha256=sha(remote),
        full_cli_readback=True,
        **verify_bytes(remote),
    )
    dump(R / "delivery_archive.json", receipt)
    print(receipt)


if __name__ == "__main__":
    if sys.argv[1] == "pack":
        pack()
    elif sys.argv[1] in ("upload", "verify"):
        transfer(sys.argv[1] == "upload")
    else:
        raise ValueError()
