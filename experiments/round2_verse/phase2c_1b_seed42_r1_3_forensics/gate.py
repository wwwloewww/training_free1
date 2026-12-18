import re, io, os, tarfile, subprocess, json, hashlib, difflib, gzip
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
R = ROOT / "results/round2_verse" / D.name
W = Path(os.environ["FORENSIC_WORK"])
BASE = "7068e60623538637f754af86054c8e57709ffcc5"
SPLIT = "bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404"
H = "a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914"
G = [
    "3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d",
    "dab01357639e466ecf96f6a997ff1b7795982fd4fafc5755fa6a7723723de4ef",
    "9f4b26d2d850fd1a4f55405ef6b93aa1917babf71a57e79251f2bbecb5c778d7",
    "7847de8802bf41664bdb533c3a3232d59880f97e2d31e324535ac4e4e3c33d14",
]
PREFIX = "oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/"
TARGET = PREFIX + D.name + "/delivery/evidence.tar.gz"
AUTH = dict.fromkeys(
    [
        "stage1c_authorized",
        "verse_full_evolution_authorized",
        "phase2c_1_evolution_authorized",
        "sealed_test_model_eval_authorized",
        "model_key_read",
    ],
    False,
)
AUTH.update(model_api_calls=0, api_tokens=0)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def dump(p, x):
    p.write_text(json.dumps(x, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


pins = read(D / "pins.json")


def local():
    for ref in ("HEAD", "origin/main"):
        assert (
            subprocess.check_output(["git", "rev-parse", ref]).decode().strip() == BASE
        )
    old = R.parent / "phase2c_1b_seed42_r2_3_v4"
    assert (
        sha((old / "delivery_archive.json").read_bytes())
        == "d727e9ffb863138a3ad82f228240092cb90148b603cffe24c284a49890b81a63"
    )
    assert (
        read(R.parent / "phase2c_probes/source_split_freeze.json")[
            "private_split_sha256"
        ]
        == SPLIT
        == read(old / "historical_integrity.json")["split_sha256"]
    )
    assert len(pins["frozen"]) == 8
    for f, h in pins["frozen"].items():
        assert (
            sha(
                (
                    ROOT
                    / "work/round2_verse/phase2b_rev12/verse-rev12-zero-v1/bundle"
                    / f
                ).read_bytes()
            )
            == h
        )
        if f.startswith("phase2b_rev8_resume/"):
            assert sha((D.parent / f).read_bytes()) == h


def archive(i):
    return W / f"{i}.gz"


def fetch():
    local()
    dump(R / "authorization.json", AUTH)
    for i, (k, h) in enumerate(pins["archives"], 1):
        p = archive(i)
        if not p.exists():
            b = subprocess.check_output(
                [
                    "/usr/local/bin/ossutil",
                    "cat",
                    PREFIX + "phase2c_1b_seed42_" + k,
                    "--read-timeout",
                    "180",
                ],
                timeout=360,
            )
            n = pins["bytes"][i - 1]
            assert len(b) >= n and (
                not b[n:] or re.fullmatch(rb"\s*[0-9.]+\(s\) elapsed\s*", b[n:])
            )
            print("object", i, n, "footer", len(b) - n, sha(b[:n]), flush=True)
            b = b[:n]
            assert sha(b) == h, i
            p.write_bytes(b)
        assert sha(p.read_bytes()) == h, i
        print("verified", i, p.stat().st_size, flush=True)


def tar(b):
    return tarfile.open(fileobj=io.BytesIO(gzip.decompress(b)), mode="r:")


def data(t, n):
    assert not any(
        s in n.lower() for s in ["final_validation", "sealed", "cell1", "cell_1", ".."]
    )
    assert t.getmember(n).isfile()
    return t.extractfile(n).read()


def obj(t, n):
    return json.loads(data(t, n))


def tree(files, dirs):
    return sha(
        json.dumps(
            {
                **{k: [m, sha(b)] for k, (m, b) in files.items()},
                **{k: [m, None] for k, m in dirs.items()},
            },
            sort_keys=True,
        ).encode()
    )


def diff(a, b):
    return "".join(
        "".join(
            difflib.unified_diff(
                a.get(k, "").splitlines(True),
                b.get(k, "").splitlines(True),
                fromfile="before/" + k,
                tofile="after/" + k,
            )
        )
        for k in sorted(a.keys() | b.keys())
    ).encode()


def check():
    local()
    assert len(pins["archives"]) == 9
    for i, (_, h) in enumerate(pins["archives"], 1):
        assert sha(archive(i).read_bytes()) == h, i
    snapshots = []
    for i, num in enumerate([1, 3, 6, 8]):
        with tar(archive(num).read_bytes()) as t:
            snapshots.append({})
            for part, h in [("h", H), ("g", G[i])]:
                prefix = "state/" + part + "/"
                files = {
                    m.name[len(prefix) :]: (m.mode, data(t, m.name))
                    for m in t
                    if m.isfile() and m.name.startswith(prefix)
                }
                dirs = {
                    m.name[len(prefix) :]: m.mode
                    for m in t
                    if m.isdir() and m.name.startswith(prefix)
                }
                assert tree(files, dirs) == h, (i, part)
                snapshots[i][part] = {k: b.decode() for k, (_, b) in files.items()}
            assert obj(t, "state/private_resume.json")["split_sha256"] == SPLIT
            assert (
                obj(t, "state/receipt.json")["lineage"]["split_sha256"]
                == "fe0706ec194bffb21c750fa165ac5022723a9f1ddfade22962434cafe1032ac7"
            )
    b = diff(snapshots[0]["g"], snapshots[3]["g"])
    assert (
        len(b) == 16499
        and sha(b) == "5c8b3b6b09b9aa0e69bdb20dfd252525590e1e10b2999825356766d62a2fbd10"
    )
    return snapshots


if __name__ == "__main__":
    fetch()
    check()
    print("gate passed")
