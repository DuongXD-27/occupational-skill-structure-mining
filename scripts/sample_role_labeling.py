"""Chọn mẫu tin để gán nhãn vai trò và chia lô (report/main.tex, mục nhận diện nhóm việc).

v2 (28/11/2026, bốn nguồn, mặc định): ``sample_v2`` chọn theo tầng (nguồn × hợp lệ/bị loại).
  - tin hợp lệ: chia theo tỉ lệ số tin hợp lệ của từng nguồn;
  - tin bị bộ lọc loại: một phần cố định (mặc định 80 tin), chia đều cho các nguồn, để đo bộ lọc
    loại nhầm bao nhiêu ở mỗi nguồn; cột ``weight`` = số tin của tầng / số tin chọn từ tầng, dùng để
    suy ra tỉ lệ cho toàn bộ dữ liệu.
v1 (07/11, chỉ ITviec): ``sample`` lấy mọi tin bị loại cộng tin hợp lệ ngẫu nhiên.
Tin trùng không vào mẫu. Thứ tự và cách chia lô chỉ phụ thuộc job_id qua hàm băm, nên chạy lại ra
đúng như cũ và không ai chọn tay tin nào vào lô nào.

    python scripts/sample_role_labeling.py --clean data/processed/jobs_clean.parquet
    python scripts/sample_role_labeling.py --version v1      # mẫu cũ
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import pandas as pd

SALT = "role-sample-v1:"


def _key(job_id: str, salt: str = SALT) -> str:
    return hashlib.sha256((salt + job_id).encode()).hexdigest()


def sample(clean: pd.DataFrame, n: int = 300, k: int = 60, batches: int = 5) -> pd.DataFrame:
    df = clean[~clean["duplicate_flag"].astype(bool)].copy()
    df = df[df["job_text"].fillna("").str.strip() != ""]
    excluded = df[~df["relevance_flag"].astype(bool)]
    kept = df[df["relevance_flag"].astype(bool)]
    n_kept = n - len(excluded)
    if n_kept < 0 or n_kept > len(kept):
        raise ValueError(f"không chọn được {n} tin: {len(excluded)} bị loại, {len(kept)} hợp lệ")
    kept = kept.assign(_h=kept["job_id"].map(_key)).sort_values("_h").head(n_kept)
    out = pd.concat([excluded.assign(stratum="excluded"), kept.assign(stratum="kept")])
    out = out.assign(_o=out["job_id"].map(lambda j: _key(j, "role-batch-v1:"))).sort_values("_o")
    out["batch"] = ""
    out.iloc[:k, out.columns.get_loc("batch")] = "K"
    rest = len(out) - k
    size = -(-rest // batches)
    for i in range(batches):
        out.iloc[k + i * size: k + (i + 1) * size, out.columns.get_loc("batch")] = f"B{i + 1}"
    return out[["job_id", "batch", "stratum"]].reset_index(drop=True)


SALT_V2 = "role-sample-v2:"


def _alloc(sizes: pd.Series, total: int) -> pd.Series:
    """Chia `total` theo tỉ lệ `sizes` (phần dư lớn nhất), không vượt cỡ tầng."""
    total = min(total, int(sizes.sum()))
    raw = sizes / sizes.sum() * total
    base = raw.astype(int).clip(upper=sizes)
    rest = total - base.sum()
    for k in (raw - base).sort_values(ascending=False).index:
        if rest <= 0:
            break
        if base[k] < sizes[k]:
            base[k] += 1
            rest -= 1
    return base


def _equal_alloc(sizes: pd.Series, total: int) -> pd.Series:
    """Chia đều `total` cho các tầng; tầng nhỏ thì lấy hết, phần thừa chia cho tầng còn chỗ."""
    total = min(total, int(sizes.sum()))
    base = pd.Series(0, index=sizes.index)
    while base.sum() < total:
        room = sizes[base < sizes].index
        if not len(room):
            break
        for k in sorted(room, key=lambda x: (base[x], x)):
            if base.sum() >= total:
                break
            base[k] += 1
    return base


def sample_v2(clean: pd.DataFrame, n: int = 300, n_excluded: int = 80, k: int = 60, batches: int = 5) -> pd.DataFrame:
    df = clean[~clean["duplicate_flag"].astype(bool)].copy()
    text = df["job_text"] if "job_text" in df else (df["job_description"].fillna("") + df["job_requirements"].fillna(""))
    df = df[text.fillna("").str.strip() != ""]
    df["stratum"] = df["relevance_flag"].astype(bool).map({True: "kept", False: "excluded"})
    df["_h"] = df["job_id"].map(lambda j: _key(j, SALT_V2))
    parts = []
    for stratum, quota, alloc in (("excluded", n_excluded, _equal_alloc), ("kept", n - n_excluded, _alloc)):
        pool = df[df["stratum"] == stratum]
        if pool.empty:
            continue
        sizes = pool.groupby("source").size()
        take = alloc(sizes, quota)
        for src, m in take.items():
            g = pool[pool["source"] == src].sort_values("_h").head(int(m))
            parts.append(g.assign(weight=round(sizes[src] / max(int(m), 1), 4)))
    out = pd.concat(parts) if parts else df.head(0).assign(weight=[])
    if len(out) < n:
        raise ValueError(f"chỉ chọn được {len(out)}/{n} tin")
    out = out.assign(_o=out["job_id"].map(lambda j: _key(j, "role-batch-v2:"))).sort_values("_o")
    out["batch"] = ""
    out.iloc[:k, out.columns.get_loc("batch")] = "K"
    rest = len(out) - k
    size = -(-rest // batches)
    for i in range(batches):
        out.iloc[k + i * size: k + (i + 1) * size, out.columns.get_loc("batch")] = f"B{i + 1}"
    return out[["job_id", "batch", "stratum", "source", "weight"]].reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--clean", default="data/processed/jobs_clean.parquet")
    ap.add_argument("--out", default="data/labels/role_sample.csv")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--k", type=int, default=60, help="số tin chồng lấn (lô K) để đo kappa")
    ap.add_argument("--batches", type=int, default=5)
    ap.add_argument("--n-excluded", type=int, default=80, help="v2: số tin bị bộ lọc loại đưa vào mẫu")
    ap.add_argument("--version", choices=["v1", "v2"], default="v2")
    a = ap.parse_args()
    clean = pd.read_parquet(a.clean)
    s = sample(clean, a.n, a.k, a.batches) if a.version == "v1" else sample_v2(clean, a.n, a.n_excluded, a.k, a.batches)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    s.to_csv(a.out, index=False)
    print(s.groupby(["batch", "stratum"]).size().unstack(fill_value=0))
    if "source" in s:
        print(s.groupby(["source", "stratum"]).size().unstack(fill_value=0))


if __name__ == "__main__":
    main()
