"""Skill Navigator — ứng dụng web chạy trên máy, chỉ dùng thư viện chuẩn của Python.

    python -m src.tasks --config config/pipeline_itviec.json     # tạo reports/tasks/app_bundle.pkl
    python -m app.server                                         # mở http://127.0.0.1:8765

Ba chức năng (report/main.tex, Phát biểu bài toán):
  1. Dán một tin: vai trò thật theo nội dung, kỹ năng bắt buộc/ưu tiên của tin, so với kỹ năng cốt lõi của vai trò.
  2. Chọn một vai trò: kỹ năng cốt lõi, "có thì tốt", đặc trưng và các chức danh thường gặp.
  3. Nhập kỹ năng của mình: hợp vai trò nào, còn thiếu kỹ năng cốt lõi nào, nên học gì tiếp.
Mọi con số lấy từ gói app_bundle.pkl do ``python -m src.tasks`` tạo; ứng dụng không đọc dữ liệu thô.
"""
from __future__ import annotations

import argparse
import json
import math
import pickle
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.parser.skill_extractor import DEFAULT_TAXONOMY, SkillExtractor, load_taxonomy  # noqa: E402
from src.tasks import requirement_level as rl  # noqa: E402
from src.tasks.common import title_rule_role  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 200_000


def _clean(o):
    """Đổi NaN/inf thành None để JSON hợp lệ."""
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else round(o, 4)
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


class Navigator:
    def __init__(self, bundle_path: Path):
        with Path(bundle_path).open("rb") as f:
            self.b = pickle.load(f)
        tax = Path(self.b.get("taxonomy_path") or DEFAULT_TAXONOMY)
        if not tax.exists():
            tax = DEFAULT_TAXONOMY
        self.extractor = SkillExtractor(tax)
        self.finder = rl.MentionFinder(tax)
        self.taxonomy = load_taxonomy(tax)
        self.skill_names = sorted(r["canonical_name"] for r in self.taxonomy)
        self.skill_group = {r["canonical_name"]: r["skill_group"] for r in self.taxonomy}
        self.table = self.b["role_skills"]
        self.core = self.b["core_summary"]

    # ---------------------------------------------------------------- 0. thông tin chung
    def meta(self) -> dict:
        b = self.b
        sizes = b["role_sizes"]
        return {
            "basis": b["basis"], "built_at": b["built_at"], "n_valid": b["n_valid"],
            "roles": [{"code": r, "name": b["role_names"][r],
                       "n_jobs": int(sizes.set_index("role").loc[r, "n_jobs"]) if r in set(sizes["role"]) else 0,
                       "analysed": bool(sizes.set_index("role").loc[r, "analysed"]) if r in set(sizes["role"]) else False}
                      for r in b["data_roles"]],
            "skills": self.skill_names,
            "acceptance": b["acceptance"],
            "task3": {m: v["recall_at_k"] for m, v in b["task3"]["methods"].items()},
        }

    # ---------------------------------------------------------------- 1. phân tích một tin
    def analyze(self, title: str, text: str, requirements: str = "") -> dict:
        doc = rl.make_document("input", title or "", text or "", requirements or "")
        mentions = rl.add_context(doc, self.finder.find(doc))
        import pandas as pd
        mdf = pd.DataFrame(mentions, columns=["job_id", "skill", "start", "end", "evidence", "field", "segment", "section"])
        if len(mdf):
            mdf["level"] = rl.apply_levels(mdf, self.b["level_method"], self.b.get("level_classifier"))
            lv = rl.job_skill_levels(mdf, mdf["level"])
        else:
            lv = pd.DataFrame(columns=["job_id", "skill", "level"])
        skills = sorted(set(self.extractor.extract("\n".join([title or "", text or "", requirements or ""]))))
        body = "\n".join([text or "", requirements or ""]).strip()
        model = self.b["role_model"]
        P = model.predict_proba([body], [skills]).iloc[0].sort_values(ascending=False)
        role = P.index[0]
        title_role = title_rule_role(title) if title else None
        evid = {}
        for m in mentions:
            evid.setdefault(m["skill"], m["segment"][:220])
        levels = [{"skill": r.skill, "level": r.level, "group": self.skill_group.get(r.skill, ""),
                   "evidence": evid.get(r.skill, "")} for r in lv.itertuples()]
        levels.sort(key=lambda x: (rl.LEVEL_RANK[x["level"]], x["skill"]))
        core = self.core.get(role, {}).get("core", []) if role in self.core else []
        have = set(lv["skill"])
        return {
            "role": role, "role_name": self.b["role_names"].get(role, role),
            "probabilities": [{"role": r, "p": float(p)} for r, p in P.items()],
            "title_role": title_role,
            "title_misleading": bool(title_role and title_role != role),
            "skills": levels,
            "n_required": int((lv["level"] == "required").sum()) if len(lv) else 0,
            "role_core": [{"skill": s, "in_posting": s in have} for s in core],
            "level_method": self.b["level_method"],
        }

    # ---------------------------------------------------------------- 2. một vai trò
    def role(self, code: str) -> dict:
        b = self.b
        if code not in b["data_roles"]:
            raise KeyError(code)
        t = self.table[self.table["role"] == code] if len(self.table) else self.table
        summ = self.core.get(code)
        top = t.sort_values(["required_rate", "present_rate"], ascending=False).head(30)
        cols = ["skill", "required_rate", "preferred_rate", "present_rate", "lift", "core_stable",
                "nice_to_have_stable", "distinctive_stable", "core_stability"]
        return {
            "code": code, "name": b["role_names"][code],
            "analysed": summ is not None,
            "n_jobs": int(summ["n_jobs"]) if summ else int(b["role_sizes"].set_index("role").loc[code, "n_jobs"]),
            "core": summ["core"] if summ else [], "nice_to_have": summ["nice_to_have"] if summ else [],
            "distinctive": summ["distinctive"] if summ else [], "core_unstable": summ["core_unstable"] if summ else [],
            "skills": [] if t.empty else [dict(zip(cols, row)) for row in top[cols].itertuples(index=False)],
            "titles": b["titles"].get(code, {}),
            "sources": b["sources"].get(code, {}),
        }

    # ---------------------------------------------------------------- 3. kỹ năng của tôi
    def match(self, skills: list[str]) -> dict:
        known = [s for s in skills if s in set(self.skill_names)]
        unknown = [s for s in skills if s not in set(self.skill_names)]
        m = self.b["profiles"].match(known)
        rec = self.b["recommender"]
        rp = rec.role_proba(known)
        nxt = rec.recommend(known, "role_aware", 8) if known else rec.recommend([], "popularity", 8)
        return {
            "skills": known, "unknown": unknown,
            "ranking": [{"role": r.role, "name": self.b["role_names"][r.role], "score": r.score,
                         "core_coverage": r.core_coverage, "core_have": r.core_have, "core_missing": r.core_missing,
                         "important_missing": r.important_missing[:8]} for r in m.itertuples()],
            "role_probability": {k: float(v) for k, v in rp.items()},
            "next_skills": nxt,
        }


def make_handler(nav: Navigator):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SkillNavigator/1"

        def log_message(self, fmt, *args):  # yên lặng, trừ lỗi
            pass

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=HTTPStatus.OK):
            self._send(code, json.dumps(_clean(obj), ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            path = self.path.split("?")[0]
            try:
                if path in ("/", "/index.html"):
                    return self._send(HTTPStatus.OK, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
                if path == "/api/meta":
                    return self._json(nav.meta())
                if path.startswith("/api/role/"):
                    return self._json(nav.role(path.rsplit("/", 1)[-1].upper()))
            except KeyError:
                return self._json({"error": "không có vai trò này"}, HTTPStatus.NOT_FOUND)
            except Exception as e:  # lỗi bất ngờ: báo về trang, không làm sập máy chủ
                return self._json({"error": str(e)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            self._json({"error": "không tìm thấy"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._json({"error": "nội dung quá dài"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            try:
                data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                if self.path == "/api/analyze":
                    return self._json(nav.analyze(str(data.get("title", "")), str(data.get("text", "")),
                                                  str(data.get("requirements", ""))))
                if self.path == "/api/match":
                    skills = [str(s) for s in data.get("skills", [])][:100]
                    return self._json(nav.match(skills))
            except Exception as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            self._json({"error": "không tìm thấy"}, HTTPStatus.NOT_FOUND)

    return Handler


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Skill Navigator")
    ap.add_argument("--bundle", default=str(ROOT / "reports/tasks/app_bundle.pkl"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    if not Path(a.bundle).exists():
        raise SystemExit(f"Chưa có {a.bundle}. Chạy trước: python -m src.tasks --config config/pipeline_itviec.json")
    nav = Navigator(Path(a.bundle))
    httpd = ThreadingHTTPServer((a.host, a.port), make_handler(nav))
    url = f"http://{a.host}:{a.port}/"
    print(f"Skill Navigator đang chạy ở {url} (Ctrl+C để dừng)")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
